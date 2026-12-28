"""Use a disposable home and mock all desktop, network and compiler calls."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import update as u


class UpdateTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base=Path(tmp.name)
        self.old=base/'release.old'
        self.old.mkdir()
        (self.old/'version').write_text('0.57.2')
        (self.old/'revision').write_text('old')
        (self.old/'abi').write_text('test')
        self.enterContext(patch.multiple(u,BASE=base,LINK=base/'runtime',CONFIG=base/'hyprland.lua'))
        self.enterContext(patch.object(sys,'argv',['update.py']))
        self.enterContext(patch.object(u,'print',create=True))
        self.run_cmd=self.enterContext(patch.object(u,'run',return_value=''))
        self.child=self.enterContext(patch.object(subprocess,'run'))
        u.switch(self.old)
        u.CONFIG.write_text(u.HOOK+'\n')

    def test_idle_only(self):
        for state,apps,busy in [('off idle','',False),('off idle','org.vinegarhq.Sober',True),
                                ('waiting rejoins=1','',True),('active','',True),('error','',True)]:
            self.run_cmd.side_effect=[state,apps]
            self.assertEqual(u.busy(),busy)

    def test_same_version_different_abi(self):
        self.run_cmd.side_effect=['0.57.2','{"abiHash":"next"}']
        self.assertFalse(u.compatible(self.old))

    def test_no_update_during_game(self):
        with (patch.object(u,'busy',return_value=True),patch.object(u,'compatible',return_value=True),
              patch.object(u,'launch') as launch,patch.object(u,'update') as fetch):
            u.main()
            launch.assert_called_once_with(self.old)
            fetch.assert_not_called()
            self.child.assert_not_called()

    def test_update_before_rebuilding_stale_source(self):
        with (patch.object(u,'busy',return_value=False),patch.object(u,'compatible',return_value=False),
              patch.object(u,'update',side_effect=lambda old:u.switch(u.BASE/'release.new')) as fetch,
              patch.object(u,'deploy') as rebuild):
            u.main()
            fetch.assert_called_once_with(self.old)
            rebuild.assert_not_called()

    def test_offline_after_upgrade(self):
        with (patch.object(u,'busy',return_value=False),patch.object(u,'compatible',return_value=False),
              patch.object(u,'update',side_effect=subprocess.TimeoutExpired('git',20)),
              patch.object(u,'deploy') as rebuild):
            u.main()
            rebuild.assert_called_once_with(self.old/'source','old',self.old)

    def test_busy_before_activation(self):
        with (patch.object(u,'busy',return_value=True),patch.object(u,'compatible',return_value=True),
              patch.object(u,'verify') as verify):
            with self.assertRaises(RuntimeError):
                u.deploy(Path(u.__file__).parent,'new',self.old)
            self.assertEqual(u.LINK.resolve(),self.old)
            verify.assert_not_called()
            self.assertEqual(list(u.BASE.glob('release.*')),[self.old])

    def test_failed_install_restores_files_and_hook(self):
        # Also works from a release's source tree, which omits the wrappers.
        src=u.BASE/'fixture'
        src.mkdir()
        for folder in ('src','tests','anti-afk'):(src/folder).mkdir()
        for name in ('Makefile','update.py','build-runtime','controller-loader.lua','loader.lua','start','uninstall'):
            (src/name).write_text('replacement')
        u.CONFIG.write_text('hl.config({})\n')
        (u.BASE/'start').write_text('original')
        (u.BASE/'start').chmod(0o700)
        (u.BASE/'settings').write_text('0 1')
        with (patch.object(u,'busy',return_value=False),patch.object(u,'compatible',return_value=True),
              patch.object(u,'verify',side_effect=RuntimeError('test failure'))):
            with self.assertRaisesRegex(RuntimeError,'test failure'):
                u.deploy(src,'new',self.old,True)
        self.assertEqual(u.LINK.resolve(),self.old)
        self.assertEqual(u.CONFIG.read_text(),'hl.config({})\n')
        self.assertEqual((u.BASE/'settings').read_text(),'0 1')
        self.assertEqual((u.BASE/'start').read_text(),'original')
        self.assertEqual((u.BASE/'start').stat().st_mode & 0o777,0o700)
        self.assertFalse((u.BASE/'loader.lua').exists())
        self.assertFalse((u.BASE/'uninstall').exists())


if __name__=='__main__':
    unittest.main()
