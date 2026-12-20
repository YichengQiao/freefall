import AppKit
import SwiftUI
import Testing
@testable import FreefallClient

/// Offscreen AppKit probe for #2503. No window, session or real Stop action.
@MainActor
struct OverlayNavigationTests {
    private func navigation(_ root: any NSAccessibilityProtocol) -> [any NSAccessibilityProtocol] {
        var result: [any NSAccessibilityProtocol] = []
        for child in root.accessibilityChildrenInNavigationOrder() ?? [] {
            guard let node = child as? any NSAccessibilityProtocol else { continue }
            result.append(node)
            result.append(contentsOf: navigation(node))
        }
        return result
    }

    @Test func onlyTheOwningPanelOffersStopAndDecorationsStayHidden() throws {
        let model = BuddyModel()
        model.state = .error
        model.labelText = "Synthetic error"
        let caption = "Synthetic transcript for navigation test"
        model.transcript(caption)
        var stops = 0
        model.onStop = { stops += 1 }

        let size = CGSize(width: 800, height: 600)
        // Both panels draw the pill. The tip is one point inside the left panel.
        let origin = CGPoint(x: model.pose.tip.x - 799, y: model.pose.tip.y - 200)
        func host(_ x: CGFloat) -> NSView {
            let overlay = OverlayRootView(model: model, origin: CGPoint(x: x, y: origin.y), size: size)
            let view = NSHostingView(rootView: overlay.environment(\.accessibilityEnabled, true))
            view.frame = CGRect(origin: .zero, size: size)
            view.layoutSubtreeIfNeeded()
            return view
        }
        let left = host(origin.x)
        let right = host(origin.x + size.width)
        defer { withExtendedLifetime((left, right)) {} }

        let owner = navigation(left)
        let neighbor = navigation(right)
        let strings = (owner + neighbor).flatMap { node in
            [node.accessibilityLabel(), node.accessibilityValue() as? String].compactMap { $0 }
        }
        #expect(strings.contains("Freefall, Synthetic error"))
        #expect(!strings.contains { $0.contains(caption) })
        #expect(!strings.contains("!"))
        let buttons = owner.filter { $0.accessibilityRole() == .button && $0.accessibilityLabel() == "Stop task" }
        #expect(buttons.count == 1)
        #expect(!neighbor.contains { $0.accessibilityLabel() == "Stop task" })
        let stop = try #require(buttons.first)
        #expect(stops == 0)
        #expect(stop.accessibilityPerformPress())
        #expect(stops == 1)
    }
}
