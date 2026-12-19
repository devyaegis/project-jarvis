import QtQuick
import QtQuick.Controls as QQC2
import org.kde.kirigami as Kirigami
import org.kde.kcmutils as KCM

KCM.SimpleKCM {
    id: page

    property string cfg_tileStyle
    property string cfg_tileStyleDefault
    property string cfg_palette
    property string cfg_paletteDefault
    property alias cfg_days: daysBox.value
    property int cfg_daysDefault

    Kirigami.FormLayout {
        QQC2.ComboBox {
            Kirigami.FormData.label: "Style:"
            textRole: "text"
            valueRole: "value"
            model: [
                { text: "Frosted glass", value: "frosted" },
                { text: "Solid card", value: "card" },
                { text: "Transparent", value: "transparent" }
            ]
            Component.onCompleted: currentIndex = Math.max(0, indexOfValue(page.cfg_tileStyle))
            onActivated: page.cfg_tileStyle = currentValue
        }

        QQC2.ComboBox {
            Kirigami.FormData.label: "Colour:"
            textRole: "text"
            valueRole: "value"
            model: [
                { text: "Green", value: "green" },
                { text: "Blue", value: "blue" },
                { text: "Purple", value: "purple" },
                { text: "Orange", value: "orange" },
                { text: "Pink", value: "pink" }
            ]
            Component.onCompleted: currentIndex = Math.max(0, indexOfValue(page.cfg_palette))
            onActivated: page.cfg_palette = currentValue
        }

        QQC2.SpinBox {
            id: daysBox
            Kirigami.FormData.label: "Days ahead (large size):"
            from: 1
            to: 31
        }
    }
}
