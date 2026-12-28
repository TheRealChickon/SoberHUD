#!/usr/bin/env python3
"""Offline tests. Never contact Roblox or launch a real client."""
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from sober_session import Stream, Game, Log, Process
from rejoin import Decision, Keeper, Finished
import rejoin

job='11111111-2222-3333-4444-555555555555'
prefix='info: Roblox: 2026-12-27T23:59:48.116Z,2.116960,ba4386c0,7,Info '
def ev(name,msg):
    return prefix+'['+name+'] '+msg

def join(account=456,place=123,j=job,universe=0):
    family=f', universeid:{universe}' if universe else ''
    return [
        ev("FLog::Output",f"! Joining game '{j}' place {place} at 127.0.0.1"),
        ev("FLog::GameJoinLoadTime",f"Report game_join_loadtime: sid:none, clienttime:0, placeid:{place}, userid:{account}{family}, referer:---"),
        ev("DFLog::NetworkClient","Connection accepted from 127.0.0.1"),
        f"debug: rbx.jni: onGameLoaded() SessionReporterState_GameLoaded placeId:{place}"]
def reason(n):
    return ev("DFLog::NetworkClient","Client:Disconnect setting replicator disconnect reason to "+str(n))
def connected():
    s=Stream()
    for line in join(): s.feed(line)
    return s
class StateTests(unittest.TestCase):
    def test_account_or_experience_change_invalidates_partial_recovery(self):
        for account, universe in [(456,234),(765,123),(765,0)]:
            s=Stream()
            for line in join(universe=123)+join(account=account,place=987,universe=universe)[:2]:
                s.feed(line)
            self.assertTrue(s.pending)
            self.assertIsNone(s.game)
            self.assertEqual(Decision().observe(s,False,15),'stop')

    def test_same_experience_requires_verified_identity(self):
        match=Game(987,456,job,99)
        self.assertTrue(match.same_experience(Game(123,456,job,99)))
        self.assertTrue(match.same_experience(Game(987,456,job)))
        for other in [Game(123,456,job),Game(987,111,job,99),Game(987,456,job,98)]:
            self.assertFalse(match.same_experience(other))

    def test_partial(self):
        for i in range(4):
            s=Stream()
            for n,line in enumerate(join()):
                if i!=n:s.feed(line)
            self.assertFalse(s.connected)
        s=connected()
        self.assertTrue(s.connected)
        self.assertEqual(s.game,Game(123,456,job))
        self.assertEqual(s.game.uri(),f'roblox://placeId=123&gameInstanceId={job}')
        self.assertEqual(s.game.uri(False),'roblox://placeId=123')
        with self.assertRaises(ValueError): Game(123,456,'a&more').uri()
    def test_reject_spoof(self):
        s=Stream()
        for line in join():
            s.feed('chat: '+line)
            s.feed(ev('FLog::Output',line))
        self.assertIsNone(s.game)
    def test_teleport_cleanup(self):
        s=connected()
        d=Decision()
        s.feed(reason(278))
        self.assertEqual(d.observe(s,True,100),'online')
        for line in join(j=job.replace('1','2')):
            s.feed(line)
        s.feed(ev("DFLog::NetworkClient","Client:Disconnect"))
        self.assertEqual(s.sequence,2)
        self.assertEqual(d.observe(s,True,130),'online')
        self.assertNotEqual(s.game.job,job)
    def test_crash_and_manual_close(self):
        for msg in ['debug: rbx.jni: onGameLeaveBegin() SessionReporterState_GameExitRequested placeId:123',
                    ev('FLog::JNIAppBridge','nativeAppBridgeV2LeaveGame:'),
                    ev('FLog::SingleSurfaceApp','leaveUGCGame: (stage:UGCGame) blocking=1.')]:
            s=connected()
            d=Decision()
            self.assertEqual(d.observe(s,False,0),'wait')
            s.feed(msg)
            self.assertEqual(d.observe(s,False,6),'stop')
        s=connected()
        d=Decision()
        self.assertEqual(d.observe(s,False,0),'wait')
        self.assertEqual(d.observe(s,False,6),'rejoin')
        s.feed("FATAL: Crash: Aborting...")
        self.assertEqual(d.observe(s,True,8),'wait')
        self.assertEqual(d.observe(s,True,35),'close')
    def test_leave_invalidates_old_game_even_if_shutdown_crashes(self):
        leave='debug: rbx.jni: onGameLeaveBegin() SessionReporterState_GameExitRequested placeId:123'
        crash='FATAL: Crash: Aborting...'
        for msg in [leave, ev('FLog::JNIAppBridge','nativeAppBridgeV2LeaveGame:'),
                    ev('FLog::JNIAppBridge','nativeAppBridgeV2DestroyApp:'),
                    ev('FLog::SingleSurfaceApp','leaveUGCGame: (stage:UGCGame) blocking=1.')]:
            with self.subTest(msg=msg):
                s=connected()
                s.feed(msg)
                s.feed(crash)
                self.assertIsNone(s.game)
                self.assertEqual(Decision().observe(s,False,30),'stop')
        # A crash can also cause later cleanup messages of its own.
        s=connected()
        s.feed(crash)
        s.feed(ev('FLog::JNIAppBridge','nativeAppBridgeV2DestroyApp:'))
        d=Decision()
        self.assertEqual(d.observe(s,False,30),'wait')
        self.assertEqual(d.observe(s,False,36),'rejoin')
    def test_leave_between_polls_cannot_recover_the_previous_game(self):
        for end in [ev('FLog::JNIAppBridge','nativeAppBridgeV2LeaveGame:'),reason(267)]:
            for place in [123,999]:
                with self.subTest(place=place,end=end):
                    s=connected()
                    s.feed(end)
                    new=join(place=place,j=job.replace('1','2'))
                    for line in new[:-1]:
                        s.feed(line)
                        self.assertTrue(s.pending)
                        self.assertIsNone(s.game)
                        self.assertEqual(Decision().observe(s,False,3),'stop')
                    s.feed(new[-1])
                    self.assertTrue(s.connected)
                    self.assertEqual(s.game,Game(place,456,job.replace('1','2')))
                    self.assertEqual(Decision().observe(s,True,5),'online')
    def test_uninterrupted_teleport_keeps_recovery(self):
        s=connected()
        s.feed(join(place=999)[0])
        d=Decision()
        self.assertEqual(d.observe(s,True,0),'wait')
        self.assertEqual(d.observe(s,False,1),'wait')
        self.assertEqual(d.observe(s,False,7),'rejoin')
    def test_disconnect_during_teleport_uses_verified_game_without_prompt(self):
        s=connected()
        s.feed(join(place=999)[0])
        s.feed(reason(277))
        d=Decision()
        self.assertEqual(d.observe(s,True,0),'wait')
        self.assertEqual(d.observe(s,True,6),'wait')
        self.assertEqual(d.observe(s,True,25),'close')
        self.assertEqual(s.game.place,123)
    def test_new_partial_teleport_starts_a_new_grace_period(self):
        s=connected(); d=Decision()
        s.feed(reason(279))
        self.assertEqual(d.observe(s,True,0),'wait')
        self.assertEqual(d.observe(s,True,25),'close')
        s.feed(join(place=987)[0])
        s.feed(reason(279))
        self.assertEqual(d.observe(s,True,26),'wait')
        self.assertEqual(d.observe(s,True,51),'close')
    def test_network_outage(self):
        s=connected()
        d=Decision()
        s.feed(reason(277))
        self.assertEqual(d.observe(s,True,0),'wait')
        self.assertEqual(d.observe(s,True,5),'prompt')
        d.prompt_at=5
        self.assertEqual(d.observe(s,True,23),'wait')
        self.assertEqual(d.observe(s,True,30),'close')
        for line in join():s.feed(line)
        self.assertEqual(d.observe(s,True,30),'online')
        self.assertTrue(s.connected)
    def test_sober_277(self):
        for text in ('Client has been disconnected with reason: Lost connection to the game server, please reconnect',
                     'Lost connection with reason : Lost connection to the game server, please reconnect'):
            s=connected()
            s.feed(ev('FLog::Network',text))
            self.assertEqual(s.lost,277)
            self.assertFalse(s.connected)
            for line in join():s.feed(line)
            self.assertTrue(s.connected)
    def test_server_closed(self):
        s=connected()
        s.feed(ev('FLog::Output','The server has shut down'))
        self.assertTrue(s.connected)
        s.feed(ev('FLog::Network','Client has been disconnected with reason: The server has shut down'))
        self.assertTrue(s.server_closed)
        self.assertFalse(s.connected)
        for line in join():s.feed(line)
        self.assertFalse(s.server_closed)
        self.assertTrue(s.connected)
    def test_cessation(self):
        for code in (264,267,268,273,280,524,600):
            s=connected();s.feed(reason(code))
            self.assertEqual(Decision().observe(s,False,99),'stop')
    def test_real_log_binding(self):
        import tempfile,os
        from datetime import datetime
        ticks=int(time.clock_gettime(time.CLOCK_BOOTTIME)*os.sysconf('SC_CLK_TCK'))
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/datetime.now().strftime('%Y-%m-%d_%H-%M-%S.log')
            p.write_text('\n'.join(join()))
            (Path(tmp)/'latest.log').symlink_to(p)
            log=Log(Process(7,ticks,'123'),Path(tmp))
            self.assertFalse(log.state.connected)
            with p.open('a') as f: f.write('\n')
            self.assertTrue(log.read().connected)
            log.close()
            with self.assertRaises(ValueError):Log(Process(7,0,'123'),Path(tmp))

    def test_browser_launch_and_restarted_verifier(self):
        import tempfile,os
        from datetime import datetime
        start=int(time.time())-9*3600
        ticks=round((time.clock_gettime(time.CLOCK_BOOTTIME)+start-time.time())*os.sysconf('SC_CLK_TCK'))
        process=Process(42,ticks,'123')
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            def stamp(t):
                return root/datetime.fromtimestamp(t).strftime('%Y-%m-%d_%H-%M-%S.log')
            old=stamp(start)
            old.write_text('\n'.join(join())+'\n')
            latest=root/'latest.log'
            latest.symlink_to(old)
            first=Log(process,root)
            self.addCleanup(first.close)
            for delay,contents in ((10,'FATAL: Crash: launch refused'),(9*3600,'\n'.join(join(789,321)))):
                other=stamp(start+delay)
                other.write_text(contents+'\n')
                latest.unlink()
                latest.symlink_to(other)
                restored=Log(process,root)
                self.assertEqual(restored.path,old)
                self.assertEqual(restored.state.game,Game(123,456,job))
                self.assertTrue(restored.state.connected)
                restored.close()
            latest.unlink()
            with old.open('a') as f:f.write(reason(277)+'\n')
            self.assertEqual(first.read().lost,277)
            restarted=Log(process,root)
            self.assertEqual(restarted.state.lost,277)
            restarted.close()
            old.unlink()
            latest.symlink_to(other)
            with self.assertRaises(ValueError):Log(process,root)

    def test_ambiguous_and_redirected_launch_logs(self):
        import tempfile,os
        from datetime import datetime
        start=int(time.time())-20
        ticks=round((time.clock_gettime(time.CLOCK_BOOTTIME)+start+.45-time.time())*os.sysconf('SC_CLK_TCK'))
        process=Process(42,ticks,'123')
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            def stamp(t):
                return root/datetime.fromtimestamp(t).strftime('%Y-%m-%d_%H-%M-%S.log')
            a,b=stamp(start),stamp(start+1)
            a.write_text('\n'.join(join())+'\n')
            b.write_text('\n'.join(join(789,321))+'\n')
            (root/'latest.log').symlink_to(b)
            with self.assertRaisesRegex(ValueError,'Ambiguous'):Log(process,root)
            a.unlink()
            valid=Log(process,root)
            self.assertEqual(valid.path,b)
            valid.close()
            b.rename(root/'unrelated')
            b.symlink_to(root/'unrelated')
            with self.assertRaisesRegex(ValueError,'Invalid'):Log(process,root)
            b.unlink()
            os.link(root/'unrelated',b)
            with self.assertRaisesRegex(ValueError,'Invalid'):Log(process,root)
            b.unlink()
            os.mkfifo(b)
            with self.assertRaisesRegex(ValueError,'Invalid'):Log(process,root)

    def test_launch_file_replaced_before_open(self):
        import tempfile,os
        from datetime import datetime
        start=int(time.time())-60
        ticks=round((time.clock_gettime(time.CLOCK_BOOTTIME)+start+.45-time.time())*os.sysconf('SC_CLK_TCK'))
        process=Process(42,ticks,'123')
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/datetime.fromtimestamp(start).strftime('%Y-%m-%d_%H-%M-%S.log')
            p.write_text('\n'.join(join())+'\n')
            saved=p.stat()
            p.rename(Path(tmp)/'old')
            p.write_text('\n'.join(join(789,321))+'\n')
            with patch('sober_session.launch_log',return_value=(p,saved)):
                with self.assertRaisesRegex(ValueError,'Invalid file'):Log(process,Path(tmp))

class KeeperTests(unittest.TestCase):
    def test_disabled_recovery_does_not_probe(self):
        from unittest.mock import Mock,call
        for code in [277,279]:
            k=Keeper('1'*24); s=connected(); s.feed(reason(code)); k.game=s.game
            k.current=Mock(process=Process(42,123,'11'))
            k.current.read.return_value=s
            k.decision.observe(s,True,0)
            with (patch.object(k,'send',side_effect=['live 42','paused']) as send,
                  patch('rejoin.sober_process',return_value=k.current.process),
                  patch.object(k,'network_ready') as probe,patch('time.monotonic',return_value=31)):
                k.monitor()
                self.assertEqual(send.call_args_list,[call(),call('check',42)])
                probe.assert_not_called()

    def test_teleport_and_disconnect_between_heartbeats(self):
        from unittest.mock import Mock,call
        for lost in [0,277]:
            k=Keeper('1'*24)
            s=Stream()
            for line in join(universe=321):s.feed(line)
            k.game=s.game
            k.current=Mock(process=Process(42,123,'11'))
            k.current.read.return_value=s
            for line in join(place=987,j=job.replace('1','2'),universe=321):s.feed(line)
            if lost:s.feed(reason(lost))
            with (patch('rejoin.sober_process',return_value=k.current.process),
                  patch.object(k,'send',return_value='live 42') as send,
                  patch('rejoin.launch') as launch):
                k.monitor()
                self.assertEqual(k.game,Game(987,456,job.replace('1','2'),321))
                self.assertIn(call('waiting') if lost else call('online',42),send.call_args_list)
                self.assertNotIn(call('changed'),send.call_args_list)
                launch.assert_not_called()

    def test_offline_start_does_not_arm_input(self):
        from unittest.mock import Mock,call
        s=connected();s.feed(reason(277))
        k=Keeper('1'*24)
        log=Mock(process=Process(42,123,'11'))
        log.read.return_value=s
        with (patch.object(k,'send',return_value='live 42') as send,
              patch('rejoin.sober_process',return_value=log.process),patch('rejoin.Log',return_value=log)):
            k.initial()
            self.assertEqual(send.call_args_list,[call(),call('disconnected',42)])
            self.assertEqual(k.game,s.game)

    def test_grace_period_and_lost_close_acknowledgement(self):
        from unittest.mock import Mock,call
        k=Keeper('1'*24); s=connected(); s.feed(reason(277)); k.game=s.game
        k.current=Mock(process=Process(42,123,'11'))
        k.current.read.return_value=s
        replies={'poll':'live 42','retry':'grace','closing':'closing'}
        def channel(op='poll',pid=0):
            if op=='close':raise TimeoutError()
            return replies.get(op,'live 42')
        k.decision.observe(s,True,0)
        with (patch.object(k,'send',side_effect=channel) as send,
              patch('rejoin.sober_process',return_value=k.current.process),
              patch('rejoin.running',return_value={'11'}),patch.object(k,'network_ready',return_value=True),
              patch('time.monotonic',side_effect=[6,23,25,25,25,27])):
            k.monitor(); k.monitor()
            self.assertNotIn(call('close',42),send.call_args_list)
            k.monitor(); k.monitor()
            self.assertEqual(send.call_args_list.count(call('close',42)),1)
            self.assertEqual(send.call_args_list.count(call('closing',42)),1)
            self.assertEqual(k.closing,25)

    def test_uri_launch_without_document_portal_or_focus_tokens(self):
        import os
        from unittest.mock import Mock
        game=Game(123,456,job)
        def fake(cmd,**kwargs):
            self.assertEqual(cmd[:3],['/usr/bin/flatpak','run','--no-documents-portal'])
            self.assertEqual(cmd[-3:],['org.vinegarhq.Sober','--',game.uri()])
            fd,=kwargs['pass_fds']
            self.assertIn(f'--instance-id-fd={fd}',cmd)
            self.assertTrue(kwargs['start_new_session'])
            for key in tokens:self.assertNotIn(key,kwargs['env'])
            os.write(fd,b'77')
            return Mock()
        tokens={k:'secret' for k in ('XDG_ACTIVATION_TOKEN','DESKTOP_STARTUP_ID','HL_INITIAL_WORKSPACE_TOKEN')}
        with patch.dict(os.environ,tokens),patch('rejoin.subprocess.Popen',side_effect=fake):
            self.assertEqual(rejoin.launch(game,True)[1],'77')

    def test_wait_for_new_game_after_leave(self):
        from unittest.mock import Mock,call
        proc=Process(42,123,'11')
        previous=connected()
        previous.feed(ev('FLog::JNIAppBridge','nativeAppBridgeV2LeaveGame:'))
        self.assertTrue(previous.ended)
        nextgame=Stream()
        for line in join(place=987):nextgame.feed(line)
        log=Mock()
        log.read.side_effect=[previous]*240+[nextgame]
        k=Keeper('1'*24)
        with (patch.object(k,'send',return_value='live 42') as send,
              patch('rejoin.sober_process',return_value=proc),patch('rejoin.Log',return_value=log),
              patch('rejoin.launch') as launch,patch('time.sleep') as wait):
            k.initial()
            self.assertEqual(wait.call_count,240)
            self.assertEqual(send.call_args_list,[call()]+[call('standby',42)]*240+[call('online',42)])
            self.assertEqual(k.game,nextgame.game)
            self.assertIs(k.current,log)
            launch.assert_not_called()
            log.close.assert_not_called()

    def test_stop_during_game_selection(self):
        from unittest.mock import Mock,call
        proc=Process(42,123,'11')
        k=Keeper('1'*24)
        log=Mock()
        log.read.return_value=Stream()
        with (patch.object(k,'send',side_effect=['live 42',Finished]) as send,
              patch('rejoin.sober_process',return_value=proc),patch('rejoin.Log',return_value=log),
              patch('rejoin.launch') as launch,patch('time.sleep')):
            with self.assertRaises(Finished):k.initial()
            self.assertEqual(send.call_args_list,[call(),call('standby',42)])
            self.assertIsNone(k.game)
            self.assertIsNone(k.current)
            log.close.assert_called_once()
            launch.assert_not_called()

    def test_heartbeat_timeout_does_not_repeat_actions(self):
        from unittest.mock import call
        k=Keeper('1'*24)
        with patch('rejoin.rpc',side_effect=[TimeoutError(),ConnectionResetError(),'missing']) as transport,patch('time.sleep') as wait:
            self.assertEqual(k.send('waiting'),'missing')
            self.assertEqual(transport.call_count,3)
            self.assertEqual(wait.call_args_list,[call(.25),call(.5)])
        for action in ('attach','close','reserve','retire','retry'):
            with patch('rejoin.rpc',side_effect=TimeoutError()) as transport:
                with self.assertRaises(TimeoutError): k.send(action,42)
                self.assertEqual(transport.call_count,1)
        with patch('rejoin.rpc',side_effect=Finished()) as transport:
            with self.assertRaises(Finished): k.send()
            self.assertEqual(transport.call_count,1)

    def test_attach_acknowledgement_lost(self):
        from unittest.mock import Mock,call
        for applied in (False,True):
            k=Keeper('1'*24)
            k.child=Mock()
            k.child.poll.return_value=None
            proc=Process(42,200,'11')
            log=Mock()
            log.process=proc
            state=connected()
            log.read.return_value=state
            k.game=state.game
            replies=['new 42',TimeoutError()] + (['live 42'] if applied else ['new 42','new 42','live 42'])
            with (patch.object(k,'send',side_effect=replies) as send,
                  patch('rejoin.sober_process',return_value=proc),patch('rejoin.Log',return_value=log),
                  patch('rejoin.launch') as launch,patch('time.sleep')):
                self.assertTrue(k.await_load('11'))
                self.assertEqual(send.call_args_list[:3],[call('launching'),call('attach',42),call()])
                self.assertEqual(log.read.call_count,1 if applied else 2)
                self.assertIs(k.current,log)
                launch.assert_not_called()

    def test_replacement_redirected_to_lobby_then_lost_before_first_poll(self):
        from unittest.mock import Mock,call
        k=Keeper('1'*24)
        k.game=Game(987,456,job,321)
        k.child=Mock()
        k.child.poll.return_value=None
        log=Mock(process=Process(42,123,'11'))
        s=Stream()
        for line in join(place=123,universe=321)+[reason(277)]:s.feed(line)
        log.read.return_value=s
        with (patch.object(k,'send',side_effect=['new 42','new 42','live 42']) as send,
              patch('rejoin.sober_process',side_effect=[None,log.process]),
              patch('rejoin.Log',return_value=log),patch('time.sleep')):
            self.assertTrue(k.await_load('11'))
            self.assertEqual(send.call_args_list,[call('launching'),call('launching'),call('attachlost',42)])
            self.assertIs(k.current,log)
            self.assertEqual(k.game.place,123)
            self.assertFalse(s.connected)

    def test_slow_network_and_cancellation(self):
        # A long DNS lookup shouldn't abandon the lease or allow a
        # disconnected helper to launch after the user pressed stop.
        from unittest.mock import Mock,call
        k=Keeper('1'*24)
        class Delayed:
            def __init__(self,target,daemon):
                assert daemon
                self.finish=target
                self.seconds=48
            def start(self): pass
            def is_alive(self): return self.seconds>0
            def join(self,timeout):
                self.seconds-=timeout
                if self.seconds==0:self.finish()
        with (patch('rejoin.threading.Thread',Delayed),patch('rejoin.reachable',return_value=True),
              patch.object(k,'send',return_value='missing') as poll,patch('rejoin.launch') as launch):
            self.assertTrue(k.network_ready())
            self.assertEqual(poll.call_args_list,[call()]*11)
            poll.side_effect=Finished()
            with self.assertRaises(Finished): k.network_ready()
            launch.assert_not_called()

    def test_temporary_inventory_errors(self):
        from unittest.mock import call
        k=Keeper('1'*24)
        with (patch('rejoin.running',side_effect=[OSError(),rejoin.subprocess.TimeoutExpired('flatpak',4),{'55'}]),
              patch('time.sleep') as wait,patch.object(k,'send',return_value='missing') as poll,
              patch('rejoin.launch') as launch):
            self.assertEqual(k.instances(),{'55'})
            self.assertEqual(wait.call_args_list,[call(2)]*2)
            self.assertEqual(poll.call_count,2)
            launch.assert_not_called()

    def test_process_check_during_live_window(self):
        from unittest.mock import Mock,call
        k=Keeper('1'*24)
        k.current=Mock()
        k.current.process=Process(42,123,'11')
        s=connected()
        k.current.read.return_value=s
        k.game=s.game
        with (patch('rejoin.sober_process',side_effect=[None,None,k.current.process,Process(42,777,'12')]),
              patch.object(k,'send',return_value='live 42') as send,
              patch('time.monotonic',side_effect=[1,10,12]),patch('rejoin.launch') as launch):
            k.monitor();k.monitor();k.monitor()
            self.assertEqual(send.call_args_list,[call(),call('waiting'),call(),call('waiting'),call(),call('online',42)])
            with self.assertRaises(Finished): k.monitor()
            self.assertEqual(send.call_args_list[-1],call('changed'))
            launch.assert_not_called()

    def test_outage_and_recovery(self):
        from unittest.mock import Mock,call
        # A long outage must not spend any launch attempts. The original
        # server is still the first choice when connectivity returns.
        k=Keeper('1'*24);k.game=Game(123,456,job)
        t=[0]
        def wait(sec):t[0]+=sec
        def channel(op,pid=0):
            return 'reserved' if op=='reserve' else 'missing'
        with (patch.object(k,'send',side_effect=channel) as send,
              patch('rejoin.running',return_value=set()),
              patch.object(k,'network_ready',side_effect=lambda:t[0]>=12*3600) as probe,
              patch('rejoin.launch',return_value=(Mock(),'11')) as launch,
              patch.object(k,'await_load',return_value=True),
              patch('time.monotonic',side_effect=lambda:t[0]),patch('time.sleep',side_effect=wait)):
            k.recover()
            self.assertGreaterEqual(t[0],12*3600)
            self.assertLessEqual(probe.call_count,12*240+1)
            self.assertIn(call('offline'),send.call_args_list)
            launch.assert_called_once_with(k.game,True)
            self.assertEqual(k.failures,1)
    def test_failed_launch_limit(self):
        from unittest.mock import Mock,call
        k=Keeper('1'*24);k.game=Game(123,456,job)
        t=[0]
        def wait(sec):t[0]+=sec
        def channel(op,pid=0):
            return 'reserved' if op=='reserve' else 'missing'
        with (patch.object(k,'send',side_effect=channel) as send,
              patch('rejoin.running',return_value=set()),patch('rejoin.reachable',return_value=True),
              patch('rejoin.launch',return_value=(Mock(),'11')) as launch,
              patch.object(k,'await_load',return_value=False),
              patch('time.monotonic',side_effect=lambda:t[0]),patch('time.sleep',side_effect=wait)):
            with self.assertRaises(Finished):k.recover()
            self.assertEqual(launch.call_count,5)
            self.assertEqual([x.args[1] for x in launch.call_args_list],[True,False,False,False,False])
            self.assertIn(call('blocked'),send.call_args_list)
            self.assertGreaterEqual(t[0],8+16+32+64)
    def test_manual_launch_during_offline_wait(self):
        from unittest.mock import call
        k=Keeper('1'*24);k.game=Game(123,456,job)
        with (patch.object(k,'send',side_effect=['missing','missing','new 77','stopped']) as send,
              patch('rejoin.running',return_value=set()),patch('time.sleep'),
              patch.object(k,'network_ready',return_value=False) as probe,patch('rejoin.launch') as launch):
            with self.assertRaises(Finished):k.recover()
            self.assertEqual(send.call_args_list,[call('waiting'),call('offline'),call('offline'),call('changed')])
            self.assertEqual(probe.call_count,1)
            launch.assert_not_called()
    def test_network_restored_during_probe(self):
        from unittest.mock import Mock,call
        # A slow probe is no longer authority to click if Sober got back
        # into the game while the probe was in flight.
        k=Keeper('1'*24)
        s=connected();s.feed(reason(277))
        k.game=s.game
        log=Mock();k.current=log;log.process=Process(42,123,'11');log.read.return_value=s
        def network():
            for line in join():s.feed(line)
            return True
        k.decision.observe(s,True,0)
        with (patch.object(k,'send',return_value='live 42') as send,
              patch('rejoin.sober_process',return_value=log.process),
              patch('rejoin.running',return_value={'11'}),
              patch('rejoin.reachable',side_effect=network),patch('time.monotonic',return_value=15)):
            k.monitor()
            self.assertTrue(s.connected)
            self.assertNotIn(call('retry',42),send.call_args_list)
            self.assertNotIn(call('close',42),send.call_args_list)
    def test_user_exit_during_probe(self):
        from unittest.mock import Mock,call
        k=Keeper('1'*24)
        s=connected();s.feed(reason(279))
        k.game=s.game
        log=Mock();k.current=log;log.process=Process(42,123,'11');log.read.return_value=s
        def network():
            s.feed('debug: rbx.jni: onGameLeaveBegin() SessionReporterState_GameExitRequested placeId:123')
            return True
        k.decision.observe(s,True,0)
        with (patch.object(k,'send',return_value='live 42') as send,
              patch('rejoin.sober_process',return_value=log.process),
              patch('rejoin.running',return_value={'11'}),patch('rejoin.launch') as launch,
              patch('rejoin.reachable',side_effect=network),patch('time.monotonic',return_value=35)):
            k.monitor()
            with self.assertRaises(Finished):k.monitor()
            self.assertIn(call('stop'),send.call_args_list)
            self.assertNotIn(call('close',42),send.call_args_list)
            launch.assert_not_called()
    def test_new_disconnect_while_old_reconnect_is_being_checked(self):
        from unittest.mock import Mock,call
        for loaded in [False,True]:
            k=Keeper('1'*24)
            s=connected()
            s.feed(reason(277))
            k.game=s.game
            log=Mock()
            k.current=log
            log.process=Process(42,123,'11')
            log.read.return_value=s
            def network():
                s.feed(ev('FLog::JNIAppBridge','nativeAppBridgeV2LeaveGame:'))
                new=join(place=999)
                for line in (new if loaded else new[:1]):s.feed(line)
                s.feed(reason(277))
                return True
            k.decision.observe(s,True,0)
            with (patch.object(k,'send',return_value='live 42') as send,
                  patch('rejoin.sober_process',return_value=log.process),
                  patch('rejoin.running',return_value={'11'}),patch('rejoin.launch') as launch,
                  patch.object(k,'network_ready',side_effect=network),patch('time.monotonic',return_value=15)):
                k.monitor()
                self.assertNotIn(call('retry',42),send.call_args_list)
                self.assertNotIn(call('close',42),send.call_args_list)
                launch.assert_not_called()
    def test_multiple_sober(self):
        k=Keeper('1'*24);k.game=Game(123,456,job)
        with patch.object(k,'send',return_value='many'),patch('rejoin.launch') as launch:
            with self.assertRaises(Finished): k.recover()
            launch.assert_not_called()
    def test_stop_precedes_launch(self):
        k=Keeper('1'*24);k.game=Game(123,456,job)
        with patch.object(k,'send',side_effect=['missing',Finished]),patch('rejoin.running',return_value=set()),patch('rejoin.reachable',return_value=True),patch('rejoin.launch') as launch:
            with self.assertRaises(Finished): k.recover()
            launch.assert_not_called()
    def test_failed_instance(self):
        from unittest.mock import Mock,call
        k=Keeper('1'*24);k.game=Game(123,456,job);k.child=Mock()
        k.child.poll.side_effect=[None,0]
        proc=Process(42,200,'11')
        fake=Mock();fake.process=proc
        s=Stream();s.feed(ev('FLog::Network','This server is no longer available.'))
        fake.read.return_value=s
        with patch.object(k,'send',side_effect=['new 42','closing','missing']) as send,patch('rejoin.sober_process',return_value=proc),patch('rejoin.Log',return_value=fake),patch('rejoin.running',return_value={'11'}),patch('time.sleep'):
            self.assertFalse(k.await_load('11'))
            self.assertIn(call('retire',42),send.call_args_list)
    def test_same_server_then_place(self):
        from unittest.mock import Mock
        k=Keeper('1'*24);k.game=Game(123,456,job)
        with patch.object(k,'send',side_effect=['missing','reserved','missing','missing','reserved']) as send,patch('rejoin.running',return_value=set()),patch('rejoin.reachable',return_value=True),patch('rejoin.launch',return_value=(Mock(),'11')) as launch,patch.object(k,'await_load',side_effect=[False,True]),patch('time.monotonic',side_effect=[0,5,50]):
            k.recover()
            self.assertEqual([x.args[1] for x in launch.call_args_list],[True,False])
            self.assertEqual([x.args[0] for x in send.call_args_list],['waiting','reserve','release','waiting','reserve'])
    def test_only_own_game(self):
        from unittest.mock import Mock
        for other_user,other_place,wrong_app,valid in [(True,False,False,False),(False,True,False,False),(False,False,True,False),(False,False,False,True)]:
            k=Keeper('1'*24);k.game=Game(123,456,job);k.child=Mock()
            k.child.poll.return_value=None
            proc=Process(42,200,'11')
            fake=Mock();fake.process=proc
            s=Stream()
            for line in join(99 if other_user else 456,321 if other_place else 123):s.feed(line)
            fake.read.return_value=s
            def channel(op,pid=0):
                return 'live 42' if op=='attach' else 'new 42'
            with patch.object(k,'send',side_effect=channel) as send,patch('rejoin.sober_process',return_value=proc),patch('rejoin.Log',return_value=fake):
                if valid:
                    self.assertTrue(k.await_load('11'))
                    self.assertEqual(k.game,s.game)
                else:
                    with self.assertRaises(Finished):k.await_load('12' if wrong_app else '11')
                    self.assertFalse(any(c.args[0]=='attach' for c in send.call_args_list))

if __name__=='__main__':unittest.main()
