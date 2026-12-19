import QtQuick
import QtQuick.Layouts
import org.kde.plasma.plasmoid
import org.kde.plasma.core as PlasmaCore
import org.kde.plasma.components as PlasmaComponents
import org.kde.plasma.plasma5support as P5Support
import org.kde.kirigami as Kirigami

// Jarvis PC Health tile:
//   small square → overall status + CPU temperature and disk
//   medium wide  → bars for disk, memory, CPU and GPU temperature
//   large        → bars + VRAM, updates, problems, and an update button
PlasmoidItem {
    id: root

    readonly property string syscheckCmd: '"$HOME/.local/bin/syscheck"'
    readonly property string tileStyle: Plasmoid.configuration.tileStyle
    readonly property string paletteName: Plasmoid.configuration.palette

    property var s: null
    property string errorText: ""
    property int seq: 0

    readonly property bool darkTheme:
        Kirigami.ColorUtils.brightnessForColor(Kirigami.Theme.backgroundColor) === Kirigami.ColorUtils.Dark
    readonly property var accents: ({
        green: ["#39d353", "#1a7f37"], blue: ["#93c5fd", "#2563eb"], purple: ["#d8b4fe", "#9333ea"],
        orange: ["#fdba74", "#ea580c"], pink: ["#f9a8d4", "#db2777"]
    })
    readonly property color accent: (accents[paletteName] || accents.green)[darkTheme ? 0 : 1]
    readonly property color warnColor: Kirigami.Theme.neutralTextColor
    readonly property color textColor: Kirigami.Theme.textColor
    readonly property real gu: Kirigami.Units.gridUnit
    readonly property int issueCount: s && s.issues ? s.issues.length : 0

    Plasmoid.icon: "computer"
    Plasmoid.backgroundHints: tileStyle === "frosted" ? PlasmaCore.Types.DefaultBackground
                            : tileStyle === "transparent" ? PlasmaCore.Types.ShadowBackground
                            : PlasmaCore.Types.NoBackground
    preferredRepresentation: Plasmoid.formFactor === PlasmaCore.Types.Planar ? fullRepresentation : compactRepresentation
    toolTipMainText: "PC Health"
    toolTipSubText: !s ? "" : issueCount ? issueCount + " thing(s) need attention" : "Everything looks fine"

    function refresh() {
        seq += 1
        exec.connectSource(syscheckCmd + " stats #stats-" + seq)
    }
    function upgrade() {
        seq += 1
        exec.connectSource(syscheckCmd + " upgrade #act-" + seq)
    }

    P5Support.DataSource {
        id: exec
        engine: "executable"
        connectedSources: []
        onNewData: function (source, data) {
            disconnectSource(source)
            if (source.indexOf("#stats-") === -1)
                return
            if (data["exit code"] === 127) {
                root.errorText = "Jarvis' syscheck isn't installed.\nRun ./install.sh in project-jarvis."
                return
            }
            try {
                root.s = JSON.parse(data["stdout"])
                root.errorText = ""
            } catch (e) {
                root.errorText = "Couldn't read system stats"
            }
        }
    }
    Timer { interval: 120000; running: true; repeat: true; onTriggered: root.refresh() }
    Component.onCompleted: refresh()

    // ---------- building blocks ----------
    component StatusBadge: RowLayout {
        spacing: Kirigami.Units.smallSpacing
        Rectangle {
            Layout.preferredWidth: root.gu * 0.75
            Layout.preferredHeight: root.gu * 0.75
            radius: width / 2
            color: root.issueCount ? root.warnColor : root.accent
        }
        PlasmaComponents.Label {
            text: !root.s ? "Checking…" : root.issueCount ? root.issueCount + (root.issueCount === 1 ? " issue" : " issues") : "All good"
            font.bold: true
        }
    }

    component StatBar: ColumnLayout {
        id: bar
        property string label
        property var value: null        // number or null
        property string unit: "%"
        property real max: 100
        property real warnAt: 85
        spacing: 2
        RowLayout {
            Layout.fillWidth: true
            PlasmaComponents.Label { text: bar.label; font: Kirigami.Theme.smallFont; opacity: 0.75; Layout.fillWidth: true }
            PlasmaComponents.Label {
                text: bar.value === null ? "—" : bar.value + bar.unit
                font: Kirigami.Theme.smallFont
                color: bar.value !== null && bar.value >= bar.warnAt ? root.warnColor : root.textColor
            }
        }
        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: Math.max(4, root.gu * 0.3)
            radius: height / 2
            color: Qt.rgba(root.textColor.r, root.textColor.g, root.textColor.b, 0.12)
            Rectangle {
                width: bar.value === null ? 0 : parent.width * Math.min(1, bar.value / bar.max)
                height: parent.height
                radius: parent.radius
                color: bar.value !== null && bar.value >= bar.warnAt ? root.warnColor : root.accent
                Behavior on width { NumberAnimation { duration: 300 } }
            }
        }
    }

    component BigStat: Column {
        property string value
        property string label
        Text {
            text: parent.value
            color: root.textColor
            font.pixelSize: root.gu * 1.5
            font.weight: Font.Light
        }
        PlasmaComponents.Label { text: parent.label; font: Kirigami.Theme.smallFont; opacity: 0.7 }
    }

    // ---------- the tile ----------
    fullRepresentation: Item {
        id: tile
        Layout.minimumWidth: root.gu * 5
        Layout.minimumHeight: root.gu * 5
        Layout.preferredWidth: root.gu * 16
        Layout.preferredHeight: root.gu * 8
        readonly property string size: (width < root.gu * 11 && height < root.gu * 11) ? "small"
                                     : (height < root.gu * 11 ? "medium" : "large")

        Rectangle {
            anchors.fill: parent
            visible: root.tileStyle === "card"
            radius: root.gu
            color: root.darkTheme ? Qt.rgba(0.086, 0.106, 0.133, 0.9) : Qt.rgba(1, 1, 1, 0.92)
            border.width: 1
            border.color: Qt.rgba(root.textColor.r, root.textColor.g, root.textColor.b, 0.08)
        }
        Loader {
            anchors.fill: parent
            // padding on every edge (frosted is smaller because Plasma's blurred frame adds its own margin)
            anchors.margins: root.tileStyle === "frosted" ? Math.round(root.gu * 0.6) : root.gu
            sourceComponent: root.errorText !== "" ? errorView
                           : tile.size === "small" ? smallView
                           : tile.size === "medium" ? mediumView : largeView
        }
    }

    Component {
        id: errorView
        PlasmaComponents.Label {
            text: root.errorText
            color: Kirigami.Theme.negativeTextColor
            wrapMode: Text.Wrap
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }
    }

    Component {
        id: smallView
        Item {
            StatusBadge { anchors { left: parent.left; top: parent.top } }
            Row {
                anchors { left: parent.left; bottom: parent.bottom }
                spacing: root.gu
                BigStat { value: root.s && root.s.cpu_temp !== null ? root.s.cpu_temp + "°" : "—"; label: "CPU" }
                BigStat { value: root.s && root.s.disk_pct !== null ? root.s.disk_pct + "%" : "—"; label: "Disk" }
            }
        }
    }

    Component {
        id: mediumView
        ColumnLayout {
            spacing: Kirigami.Units.smallSpacing
            StatusBadge {}
            GridLayout {
                Layout.fillWidth: true
                columns: 2
                columnSpacing: root.gu
                rowSpacing: Kirigami.Units.smallSpacing
                StatBar { Layout.fillWidth: true; label: "Disk"; value: root.s ? root.s.disk_pct : null }
                StatBar { Layout.fillWidth: true; label: "Memory"; value: root.s ? root.s.mem_pct : null; warnAt: 90 }
                StatBar { Layout.fillWidth: true; label: "CPU"; value: root.s ? root.s.cpu_temp : null; unit: "°C" }
                StatBar { Layout.fillWidth: true; label: "GPU"; value: root.s ? root.s.gpu_temp : null; unit: "°C" }
            }
            Item { Layout.fillHeight: true }
        }
    }

    Component {
        id: largeView
        Flickable {
            contentHeight: lcol.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ColumnLayout {
                id: lcol
                width: parent.width
                spacing: Kirigami.Units.largeSpacing
                StatusBadge {}
                StatBar { Layout.fillWidth: true; label: "Disk" + (root.s && root.s.disk_free ? " · " + root.s.disk_free + " free" : ""); value: root.s ? root.s.disk_pct : null }
                StatBar { Layout.fillWidth: true; label: "Memory"; value: root.s ? root.s.mem_pct : null; warnAt: 90 }
                StatBar { Layout.fillWidth: true; label: "CPU temperature"; value: root.s ? root.s.cpu_temp : null; unit: "°C" }
                StatBar { Layout.fillWidth: true; label: "GPU temperature"; value: root.s ? root.s.gpu_temp : null; unit: "°C" }
                StatBar {
                    Layout.fillWidth: true
                    visible: !!(root.s && root.s.vram_total)
                    label: "GPU memory" + (root.s && root.s.vram_total ? " · " + root.s.vram_used + " / " + root.s.vram_total + " MB" : "")
                    value: root.s && root.s.vram_total ? Math.round(100 * root.s.vram_used / root.s.vram_total) : null
                    warnAt: 95
                }
                RowLayout {
                    Layout.fillWidth: true
                    PlasmaComponents.Label {
                        Layout.fillWidth: true
                        text: !root.s || root.s.updates === null ? "Updates: not checked yet"
                            : root.s.updates === 0 ? "Up to date"
                            : root.s.updates + " update" + (root.s.updates === 1 ? "" : "s") + " available"
                        opacity: 0.8
                    }
                    PlasmaComponents.Button {
                        visible: !!root.s && root.s.updates > 0
                        text: "Update"
                        icon.name: "system-software-update"
                        onClicked: root.upgrade()
                    }
                }
                Repeater {
                    model: root.s && root.s.issues ? root.s.issues : []
                    PlasmaComponents.Label {
                        required property string modelData
                        Layout.fillWidth: true
                        text: "• " + modelData
                        wrapMode: Text.Wrap
                        color: root.warnColor
                        font: Kirigami.Theme.smallFont
                    }
                }
            }
        }
    }
}
