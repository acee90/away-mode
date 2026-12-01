import SwiftUI

enum MonitorStyle {
    static let accent = Color(red: 0.08, green: 0.81, blue: 0.78)
    static let switchOn = Color(red: 0.0, green: 0.76, blue: 0.80)
    static let secondaryText = Color(red: 0.74, green: 0.78, blue: 0.83)
    static let ink = Color(red: 0.055, green: 0.10, blue: 0.17)
    static let card = Color(red: 0.063, green: 0.106, blue: 0.176)
    static let switchOff = Color(red: 0.20, green: 0.26, blue: 0.34)

}

struct PressScaleButtonStyle: ButtonStyle {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.isEnabled) private var isEnabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .scaleEffect(configuration.isPressed && isEnabled && !reduceMotion ? 0.96 : 1)
            .animation(reduceMotion ? nil : .easeOut(duration: 0.15), value: configuration.isPressed)
    }
}

struct SavingsClock: View {
    let savings: MonitorOffSession
    let asOf: Date
    let running: Bool

    var body: some View {
        if running {
            TimelineView(.periodic(from: asOf, by: 1)) { tick in
                let elapsed = max(0, tick.date.timeIntervalSince(asOf))
                Text(MonitorOffSession(seconds: savings.seconds + elapsed).clockText)
            }
        } else {
            Text(savings.clockText)
        }
    }
}
