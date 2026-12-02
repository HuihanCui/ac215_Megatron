import WebKit
import XCTest
@testable import HealthOpsUploaderApp

/// Exercise WebKit's module loading and account transport without a network or an LLM.
@MainActor final class WorkspaceTests: XCTestCase, WKScriptMessageHandlerWithReply {
    func testBundledWorkspaceReadsJournalAndFiltersBodyMap() async throws {
        let config = WKWebViewConfiguration()
        config.setURLSchemeHandler(BundledWorkspace(), forURLScheme: "healthops")
        config.userContentController.addScriptMessageHandler(self, contentWorld: .page, name: "healthopsAccount")
        let view = WKWebView(frame: CGRect(x: 0, y: 0, width: 390, height: 800), configuration: config)
        view.load(URLRequest(url: BundledWorkspace.index))
        try await until("document.querySelector('#send')?.disabled === false", in: view)
        _ = try await view.evaluateJavaScript("document.querySelector('[data-page=ask]').click()")
        try await until("document.querySelector('#suggestions').innerText.includes('For my step counts yesterday, which device should I trust?')", in: view)
        _ = try await view.evaluateJavaScript("document.querySelector('[data-page=journal]').click()")
        try await until("document.querySelectorAll('#jentries li').length === 2", in: view)
        _ = try await view.evaluateJavaScript("document.querySelector('#jback [data-region=soleus].logged').dispatchEvent(new MouseEvent('click', {bubbles: true}))")
        try await until("document.querySelector('#jstatus').textContent === 'soleus · 1 entry'", in: view)
    }

    private func until(_ expression: String, in view: WKWebView) async throws {
        for _ in 0..<100 {
            if let ok = try? await view.evaluateJavaScript("Boolean(\(expression))") as? Bool, ok { return }
            try await Task.sleep(for: .milliseconds(100))
        }
        XCTFail("Workspace did not reach \(expression)")
        throw URLError(.timedOut)
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage,
                               replyHandler: @escaping (Any?, String?) -> Void) {
        let path = (message.body as? [String: Any])?["path"] as? String ?? ""
        let json: String
        switch path.split(separator: "?").first {
        case "/v1/me": json = #"{"display_name":"Fixture","data_mode":"synthetic"}"#
        case "/v1/tools/daily-summary": json = #"{"series":[]}"#
        case "/v1/journal/days": json = "[]"
        case "/v1/journal/events":
            json = #"[{"kind":"workout","note":"Seated calf raises","regions":["soleus"]},{"kind":"meal","note":"Noodles","regions":["stomach"]}]"#
        default: replyHandler(nil, "Unexpected workspace API"); return
        }
        replyHandler(["text": json, "status": 200, "headers": [String: String]()], nil)
    }
}
