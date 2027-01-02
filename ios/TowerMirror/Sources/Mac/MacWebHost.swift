import SwiftUI

struct MacWebHost: NSViewControllerRepresentable {
    @EnvironmentObject var model: AppModel
    @EnvironmentObject var actions: MacWebActions
    let base: URL
    let tick: Int

    func makeNSViewController(context: Context) -> MacWebController {
        let controller = MacWebController(model: model)
        actions.controller = controller
        MacReminderDelegate.mainController = controller
        return controller
    }

    func updateNSViewController(_ controller: MacWebController, context: Context) {
        controller.sessionFloat.refresh()
        controller.sync(base: base, tick: tick)
    }
}
