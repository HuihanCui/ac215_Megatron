import WebKit
import XCTest
@testable import HealthOpsUploaderApp

/// Exercise WebKit's module loading and account transport without a network or an LLM.
@MainActor final class WorkspaceTests: XCTestCase, WKScriptMessageHandlerWithReply {
    private let workoutID = UUID().uuidString.lowercased()
    private var workoutNote: String? = "Seated calf raises"
    private let mealID = UUID().uuidString.lowercased()

    func testAccountRequestsEditAndDeleteOnlyAnIndividualJournalEntry() throws {
        let server = URL(string: "https://account.example")!
        let item = "/v1/journal/events/\(UUID().uuidString.lowercased())"
        let fields = ["kind": "meal", "day": "2026-12-01", "note": "Noodles"]
        func make(_ method: String, _ path: String, _ body: Any = NSNull()) -> URLRequest? {
            BundledWorkspace.apiRequest(["method": method, "path": path, "body": body],
                                        server: server, token: "fixture", dataMode: "synthetic")
        }

        let edit = try XCTUnwrap(make("PUT", item + "?timezone=America%2FNew_York", fields))
        XCTAssertEqual(edit.url?.absoluteString, server.absoluteString + item + "?timezone=America%2FNew_York")
        XCTAssertEqual(edit.httpMethod, "PUT")
        XCTAssertEqual(edit.value(forHTTPHeaderField: "Authorization"), "Bearer fixture")
        XCTAssertEqual(edit.value(forHTTPHeaderField: "Content-Type"), "application/json")
        let data = try XCTUnwrap(edit.httpBody)
        XCTAssertEqual(try JSONSerialization.jsonObject(with: data) as? [String: String], fields)
        let deletion = try XCTUnwrap(make("DELETE", item))
        XCTAssertEqual(deletion.httpMethod, "DELETE")
        XCTAssertNil(deletion.httpBody)
        for request in [edit, deletion] {
            XCTAssertEqual(request.value(forHTTPHeaderField: "X-HealthOps-Data-Kind"), "synthetic")
        }
        XCTAssertNotNil(make("GET", "/v1/journal/events?day=2026-12-01"))
        XCTAssertNotNil(make("POST", "/v1/assistant/ask", ["question": "What did I log yesterday?"]))
        XCTAssertNil(make("PUT", item))
        XCTAssertNil(make("DELETE", item, fields))
        XCTAssertNil(make("PATCH", item, fields))
        XCTAssertNil(make("DELETE", "/v1/journal/events"))
        XCTAssertNil(make("POST", "/v1/journal/events", fields))
        XCTAssertNil(make("DELETE", item + "/another"))
        XCTAssertNil(make("DELETE", "/v1/journal/events/invalid"))
        XCTAssertNil(make("DELETE", "https://other.example" + item))
    }

    func testBundledWorkspaceReadsFiltersEditsAndDeletesOneEntry() async throws {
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
        _ = try await view.evaluateJavaScript("""
            document.querySelector('#jentries li button').click();
            document.querySelector('#entry-note').value = 'Seated calf raises for ten minutes';
            document.querySelector('#entry-confirm').click();
            """)
        try await until("document.querySelector('#jentries').textContent.includes('for ten minutes')", in: view)
        _ = try await view.evaluateJavaScript("""
            document.querySelector('#jentries .delete-entry').click();
            document.querySelector('#entry-confirm').click();
            """)
        try await until("document.querySelectorAll('#jentries li').length === 1 && document.querySelector('#jentries').textContent.includes('Noodles')", in: view)
        XCTAssertNil(workoutNote)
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
        guard let args = message.body as? [String: Any],
              let request = BundledWorkspace.apiRequest(args, server: URL(string: "https://account.example")!,
                                                        token: "fixture", dataMode: "synthetic"),
              let path = request.url?.path
        else { replyHandler(nil, "Unexpected workspace request."); return }
        let json: String
        let workoutPath = "/v1/journal/events/" + workoutID
        switch (request.httpMethod, path) {
        case ("GET", "/v1/me"): json = #"{"display_name":"Fixture","data_mode":"synthetic"}"#
        case ("GET", "/v1/tools/daily-summary"): json = #"{"series":[]}"#
        case ("GET", "/v1/journal/days"): json = "[]"
        case ("GET", "/v1/journal/events"):
            var rows: [[String: Any]] = []
            if let workoutNote {
                rows.append(["id": workoutID, "day": "2020-12-01", "kind": "workout", "note": workoutNote,
                             "activity": "seated_calf_raise", "regions": ["soleus"]])
            }
            rows.append(["id": mealID, "day": "2020-12-01", "kind": "meal", "note": "Noodles",
                         "activity": "unknown", "regions": ["digestive"]])
            do { json = String(decoding: try JSONSerialization.data(withJSONObject: rows), as: UTF8.self) }
            catch { replyHandler(nil, error.localizedDescription); return }
        case ("PUT", workoutPath):
            guard let data = request.httpBody,
                  let fields = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let note = fields["note"] as? String else { replyHandler(nil, "Invalid journal edit"); return }
            workoutNote = note
            json = "{}"
        case ("DELETE", workoutPath):
            workoutNote = nil
            json = #"{"deleted":1}"#
        default: replyHandler(nil, "Unexpected workspace API"); return
        }
        replyHandler(["text": json, "status": 200, "headers": [String: String]()], nil)
    }
}
