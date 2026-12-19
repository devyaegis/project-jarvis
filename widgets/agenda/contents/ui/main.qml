import QtQuick
import QtQuick.Layouts
import org.kde.plasma.plasmoid
import org.kde.plasma.core as PlasmaCore
import org.kde.plasma.components as PlasmaComponents
import org.kde.plasma.plasma5support as P5Support
import org.kde.kirigami as Kirigami

// Jarvis Agenda tile:
//   small square → date + next thing on today
//   medium wide  → date + today's list
//   large        → the next few days, plus overdue to-dos
PlasmoidItem {
    id: root

    readonly property string plannerCmd: '"$HOME/.local/bin/planner"'
    readonly property string tileStyle: Plasmoid.configuration.tileStyle
    readonly property string paletteName: Plasmoid.configuration.palette
    readonly property int daysAhead: Plasmoid.configuration.days

    property var agenda: null
    property string errorText: ""
    property int seq: 0
    property date now: new Date()

    readonly property bool darkTheme:
        Kirigami.ColorUtils.brightnessForColor(Kirigami.Theme.backgroundColor) === Kirigami.ColorUtils.Dark
    readonly property var accents: ({
        green: ["#39d353", "#1a7f37"], blue: ["#93c5fd", "#2563eb"], purple: ["#d8b4fe", "#9333ea"],
        orange: ["#fdba74", "#ea580c"], pink: ["#f9a8d4", "#db2777"]
    })
    readonly property color accent: (accents[paletteName] || accents.green)[darkTheme ? 0 : 1]
    readonly property color textColor: Kirigami.Theme.textColor
    readonly property real gu: Kirigami.Units.gridUnit

    Plasmoid.icon: "view-calendar-day"
    Plasmoid.backgroundHints: tileStyle === "frosted" ? PlasmaCore.Types.DefaultBackground
                            : tileStyle === "transparent" ? PlasmaCore.Types.ShadowBackground
                            : PlasmaCore.Types.NoBackground
    preferredRepresentation: Plasmoid.formFactor === PlasmaCore.Types.Planar ? fullRepresentation : compactRepresentation
    toolTipMainText: "Agenda"
    toolTipSubText: today ? (today.length + " thing(s) today") : ""

    // ---------- data ----------
    function run(args, tag) {
        seq += 1
        exec.connectSource(plannerCmd + " " + args + " #" + tag + "-" + seq)
    }
    function refresh() { run("agenda --json --days " + Math.max(1, daysAhead), "json") }
    function finishTodo(id) { run("todo done " + id, "act") }

    // one flat, sorted list per day: {kind: event|reminder|todo, time, text, id}
    function itemsFor(day) {
        if (!day) return []
        const list = []
        day.events.forEach(e => list.push({ kind: "event", time: e.time || "", text: e.title, id: e.id, end: e.end }))
        day.reminders.forEach(r => list.push({ kind: "reminder", time: r.time, text: r.text, id: r.id }))
        day.todos_due.forEach(t => list.push({ kind: "todo", time: "", text: t.text, id: t.id }))
        return list.sort((a, b) => (a.time || "") < (b.time || "") ? -1 : 1)
    }
    readonly property var today: agenda ? itemsFor(agenda.days[0]) : []
    readonly property var nextItem: {
        const hhmm = Qt.formatTime(now, "HH:mm")
        const timed = today.filter(i => i.time && i.time >= hhmm)
        if (timed.length) return timed[0]
        const untimed = today.filter(i => !i.time)
        return untimed.length ? untimed[0] : null
    }
    function dayTitle(iso) {
        const d = new Date(iso + "T12:00:00")
        const diff = Math.round((d - new Date(Qt.formatDate(now, "yyyy-MM-dd") + "T12:00:00")) / 86400000)
        return diff === 0 ? "Today" : diff === 1 ? "Tomorrow" : Qt.formatDate(d, "dddd")
    }

    P5Support.DataSource {
        id: exec
        engine: "executable"
        connectedSources: []
        onNewData: function (source, data) {
            disconnectSource(source)
            if (data["exit code"] === 127) {
                root.errorText = "Jarvis' planner isn't installed.\nRun ./install.sh in project-jarvis."
                return
            }
            if (source.indexOf("#json-") !== -1) {
                try {
                    root.agenda = JSON.parse(data["stdout"])
                    root.errorText = ""
                } catch (e) {
                    root.errorText = "Couldn't read the agenda"
                }
            } else {
                root.refresh()
            }
        }
    }
    Timer {
        interval: 60000; running: true; repeat: true
        onTriggered: { root.now = new Date(); root.refresh() }
    }
    Component.onCompleted: refresh()
    onDaysAheadChanged: refresh()

    // ---------- building blocks ----------
    component DateBlock: Column {
        property real sizeFactor: 1
        PlasmaComponents.Label {
            text: Qt.formatDate(root.now, "dddd").toUpperCase()
            color: root.accent
            font.pixelSize: root.gu * 0.65 * parent.sizeFactor
            font.bold: true
            font.letterSpacing: 1
        }
        Text {
            text: Qt.formatDate(root.now, "d")
            color: root.textColor
            font.pixelSize: root.gu * 2.6 * parent.sizeFactor
            font.weight: Font.Light
        }
        PlasmaComponents.Label {
            text: Qt.formatDate(root.now, "MMMM")
            opacity: 0.7
            font.pixelSize: root.gu * 0.7 * parent.sizeFactor
        }
    }

    component ItemRow: RowLayout {
        id: row
        property var item
        spacing: Kirigami.Units.smallSpacing
        Rectangle {   // event bar / reminder dot / to-do box
            Layout.alignment: Qt.AlignVCenter
            Layout.preferredWidth: row.item.kind === "event" ? 3 : root.gu * 0.7
            Layout.preferredHeight: root.gu * 0.7
            radius: row.item.kind === "reminder" ? width / 2 : (row.item.kind === "todo" ? 3 : 1.5)
            color: row.item.kind === "todo" ? "transparent" : root.accent
            border.width: row.item.kind === "todo" ? 1.5 : 0
            border.color: Qt.rgba(root.textColor.r, root.textColor.g, root.textColor.b, 0.6)
            TapHandler {
                enabled: row.item.kind === "todo"
                onTapped: root.finishTodo(row.item.id)
            }
        }
        PlasmaComponents.Label {
            visible: row.item.time !== ""
            text: row.item.time
            color: root.accent
        }
        PlasmaComponents.Label {
            text: row.item.text
            elide: Text.ElideRight
            Layout.fillWidth: true
        }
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
            DateBlock { anchors { left: parent.left; top: parent.top } }
            Column {
                anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
                PlasmaComponents.Label {
                    width: parent.width
                    text: root.nextItem ? ((root.nextItem.time ? root.nextItem.time + "  " : "") + root.nextItem.text)
                                        : "Nothing planned"
                    elide: Text.ElideRight
                    font.bold: root.nextItem !== null
                    opacity: root.nextItem ? 1 : 0.6
                }
                PlasmaComponents.Label {
                    visible: root.today.length > 1
                    text: "+" + (root.today.length - 1) + " more today"
                    font: Kirigami.Theme.smallFont
                    opacity: 0.6
                }
            }
        }
    }

    Component {
        id: mediumView
        RowLayout {
            spacing: root.gu
            DateBlock { Layout.alignment: Qt.AlignTop; sizeFactor: 0.9 }
            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: Kirigami.Units.smallSpacing
                readonly property int fits: Math.max(1, Math.floor(height / (root.gu * 1.35)))
                PlasmaComponents.Label {
                    visible: root.today.length === 0
                    text: "Nothing planned today"
                    opacity: 0.6
                }
                Repeater {
                    model: root.today.slice(0, parent.fits - (root.today.length > parent.fits ? 1 : 0))
                    ItemRow {
                        required property var modelData
                        item: modelData
                        Layout.fillWidth: true
                    }
                }
                PlasmaComponents.Label {
                    visible: root.today.length > parent.fits
                    text: "+" + (root.today.length - parent.fits + 1) + " more"
                    font: Kirigami.Theme.smallFont
                    opacity: 0.6
                }
                Item { Layout.fillHeight: true }
            }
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
                DateBlock { sizeFactor: 0.8 }
                Repeater {
                    model: root.agenda ? root.agenda.days.filter((d, i) => i === 0 || root.itemsFor(d).length > 0) : []
                    ColumnLayout {
                        required property var modelData
                        Layout.fillWidth: true
                        spacing: 2
                        PlasmaComponents.Label {
                            text: root.dayTitle(modelData.date)
                            font.bold: true
                            opacity: 0.8
                        }
                        PlasmaComponents.Label {
                            visible: root.itemsFor(modelData).length === 0
                            text: "Nothing planned"
                            opacity: 0.6
                        }
                        Repeater {
                            model: root.itemsFor(modelData)
                            ItemRow {
                                required property var modelData
                                item: modelData
                                Layout.fillWidth: true
                            }
                        }
                    }
                }
                ColumnLayout {
                    visible: !!root.agenda && root.agenda.overdue_todos.length > 0
                    Layout.fillWidth: true
                    spacing: 2
                    PlasmaComponents.Label {
                        text: "Overdue"
                        font.bold: true
                        color: Kirigami.Theme.negativeTextColor
                    }
                    Repeater {
                        model: root.agenda ? root.agenda.overdue_todos : []
                        ItemRow {
                            required property var modelData
                            item: ({ kind: "todo", time: "", text: modelData.text, id: modelData.id })
                            Layout.fillWidth: true
                        }
                    }
                }
                PlasmaComponents.Label {
                    text: "Click a to-do's box to tick it off"
                    font: Kirigami.Theme.smallFont
                    opacity: 0.5
                }
            }
        }
    }
}
