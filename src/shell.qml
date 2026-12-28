import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Hyprland
import Quickshell.Wayland

ShellRoot {
    IpcHandler { target: "soberHud"; function healthy(): bool { return true } }
    Timer {
        id: refresh
        interval: 180
        triggeredOnStart: false
        running: true
        onTriggered: {
            Hyprland.refreshMonitors()
            Hyprland.refreshWorkspaces()
            Hyprland.refreshToplevels()
        }
    }
    Connections {
        target: Hyprland
        function onRawEvent(e) {
            if (["openwindow","activewindowv2","activespecial","fullscreen","changefloatingmode","closewindow",
                 "movewindowv2","workspacev2","monitoraddedv2","monitorremoved","moveworkspacev2","minimize",
                 "resizeactive","configreloaded"].includes(e.name)) refresh.restart()
        }
    }
    Variants {
        model: Quickshell.screens
        Scope {
            id: output
            required property var modelData
            readonly property var monitor: Hyprland.monitors.values.find(m=>m.name===modelData.name) || null
            readonly property var game: {
                const ws = monitor?.activeWorkspace
                if (!ws || monitor?.lastIpcObject?.specialWorkspace?.id) return null
                for (const w of Hyprland.toplevels.values) {
                    if (w.workspace?.id !== ws.id && !w.lastIpcObject?.pinned) continue
                    const m = w.lastIpcObject
                    if (m?.class !== "org.vinegarhq.Sober" ||
                        m.hidden || !m.mapped || !m.at || !m.size || w.wayland?.minimized) continue
                    if (m.size[0] >= 320 && m.size[1] >= 112) return m
                }
                return null
            }
            readonly property int span: game ? Math.min(552, game.size[0]-24) : 292
            readonly property string identity: game ? [game.address,game.pid,...game.size,span].join(" ") : ""
            property var state: null
            property bool busy: false
            onIdentityChanged: {
                state=null
                busy=false
                if (worker.running) worker.running=false
                restart.restart()
            }
            Timer {
                id: restart
                interval: 300
                running: true
                onTriggered: {
                    if (!output.identity) return
                    if (worker.running) { restart.restart(); return }
                    worker.target=output.identity
                    worker.command=["/usr/bin/python3","-B",Quickshell.shellPath("hud.py"),...worker.target.split(" ")]
                    worker.running=true
                }
            }
            Process {
                id: worker
                property string target: ""
                stdinEnabled: true
                stdout: SplitParser {
                    onRead: line => {
                        if (worker.target!==output.identity) return
                        output.state=JSON.parse(line)
                        output.busy=false
                    }
                }
                onExited: {
                    output.state=null
                    output.busy=false
                    if (output.identity) restart.restart()
                }
            }
            PanelWindow {
                id: hud
                screen: output.modelData
                anchors { left: true; top: true }
                readonly property var info: output.state
                // A tiled neighbour or another monitor may have focus. Only
                // avoid surfaces that actually cover the chosen part of Sober.
                readonly property var place: {
                    const game=output.game
                    if (!game || !info?.spots) return null
                    const covers=[]
                    for (const win of Hyprland.toplevels.values) {
                        const m=win.lastIpcObject
                        if (!m?.at || !m.size || m.hidden || !m.mapped || m.address===game.address ||
                            (m.workspace?.id!==game.workspace?.id && !m.pinned) || win.wayland?.minimized) continue
                        if (!m.pinned && m.focusHistoryID>=game.focusHistoryID && !(m.floating && !game.floating)) continue
                        covers.push(m)
                    }
                    for (const [left,top,width] of info.spots) {
                        const x=game.at[0]+left, y=game.at[1]+top
                        if (covers.some(m=>x<m.at[0]+m.size[0] && x+width>m.at[0] &&
                                           y<m.at[1]+m.size[1] && y+44>m.at[1])) continue
                        return {x:x-output.modelData.x,y:y-output.modelData.y,width:width}
                    }
                    return null
                }
                margins.left: place?.x ?? 0
                margins.top: place?.y ?? 0
                implicitWidth: place?.width ?? output.span
                implicitHeight: 44
                visible: !!place && !!info?.live && margins.left>=0 && margins.top>=0 &&
                    margins.left+implicitWidth<=output.modelData.width && margins.top+44<=output.modelData.height
                color: "transparent"
                exclusionMode: ExclusionMode.Ignore
                WlrLayershell.layer: WlrLayer.Overlay
                WlrLayershell.namespace: "sober-hud"
                WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
                mask: Region { item: controls; radius: 22 }
                Rectangle {
                    anchors.fill: parent
                    radius: 22
                    color: "#e6151518"
                    Row {
                        id: controls
                        height: 44
                        Repeater {
                            model: ["afk","rejoin"]
                            delegate: Rectangle {
                                id: button
                                required property string modelData
                                readonly property string value: hud.info?.[modelData] ?? "?"
                                width: modelData==="afk" ? 118 : 142
                                height: 44
                                radius: 22
                                color: hit.pressed ? "#40ffffff" : hit.containsMouse ? "#22ffffff" : "transparent"
                                Behavior on color { ColorAnimation { duration: 100 } }
                                function toggle() {
                                    if (!output.busy && worker.running && worker.target===output.identity) {
                                        output.busy=true
                                        worker.write(modelData+"\n")
                                    }
                                }
                                Accessible.role: Accessible.Button
                                Accessible.name: label.text
                                Accessible.onPressAction: toggle()
                                Text {
                                    id: label
                                    anchors.centerIn: parent
                                    text: (button.modelData==="afk" ? "Anti-AFK " : "Auto Rejoin ")+button.value
                                    font.family: "Adwaita Sans"
                                    font.pixelSize: button.value.length>3 ? 12 : 14
                                    font.weight: Font.DemiBold
                                    color: button.value==="On" ? "white" : "#ffd3ae"
                                    scale: hit.containsMouse ? 1.035 : 1
                                    Behavior on scale { NumberAnimation { duration: 100 } }
                                }
                                MouseArea {
                                    id: hit
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: button.toggle()
                                }
                            }
                        }
                    }
                    Rectangle { x:118; y:13; width:1; height:18; color:"#36ffffff" }
                    Column {
                        x:270
                        visible: parent.width>306
                        width: Math.max(0,parent.width-x-16)
                        anchors.verticalCenter: parent.verticalCenter
                        Repeater {
                            model: [hud.info?.title ?? "",hud.info?.user ?? ""]
                            Text {
                                required property string modelData
                                required property int index
                                text: modelData
                                textFormat: Text.PlainText
                                width: parent.width
                                elide: Text.ElideRight
                                font.family: "Adwaita Sans"
                                font.pixelSize: index ? 12 : 14
                                font.weight: index ? Font.Medium : Font.DemiBold
                                color: index ? "#ceced4" : "white"
                            }
                        }
                    }
                }
            }
        }
    }
}
