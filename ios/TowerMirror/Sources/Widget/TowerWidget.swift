import SwiftUI
import WidgetKit

@main
struct TowerWidgets: WidgetBundle {
    var body: some Widget {
        VoiceCard()
        if #available(iOS 18.0, *) { VoiceControl() }
    }
}
