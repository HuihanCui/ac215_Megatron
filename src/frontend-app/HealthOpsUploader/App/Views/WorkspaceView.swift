import HealthOpsCore
import SwiftUI
import WebKit

/// The classroom uses its own website cookie. Only a verified account uses the bundled UI
/// and native transport. A remote page never receives the native account's credentials.
struct WorkspaceView: View {
    let model: AppModel
    let account: IdentitySession.Verified?
    @State private var failure: String?
    @State private var attempt = 0

    var body: some View {
        if let failure {
            ContentUnavailableView {
                Label("Workspace unavailable", systemImage: "wifi.exclamationmark")
            } description: {
                Text(failure)
            } actions: {
                Button("Retry") { self.failure = nil; attempt += 1 }
            }
        } else {
            WorkspaceBrowser(model: model, account: account, failed: { failure = $0 })
                .id(attempt)
        }
    }
}

private struct WorkspaceBrowser: UIViewRepresentable {
    static let classroom = URL(string: "https://healthops-classroom-799925593771.us-central1.run.app")!
    let model: AppModel
    let account: IdentitySession.Verified?
    let failed: (String) -> Void

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeUIView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        if account != nil {
            config.websiteDataStore = .nonPersistent()
            config.setURLSchemeHandler(BundledWorkspace(), forURLScheme: "healthops")
            config.userContentController.addScriptMessageHandler(context.coordinator, contentWorld: .page, name: "healthopsAccount")
        }
        let view = WKWebView(frame: .zero, configuration: config)
        view.navigationDelegate = context.coordinator
        if account != nil {
            view.load(URLRequest(url: BundledWorkspace.index))
        } else {
            view.load(URLRequest(url: Self.classroom))
        }
        return view
    }

    func updateUIView(_ view: WKWebView, context: Context) {}

    static func dismantleUIView(_ view: WKWebView, coordinator: Coordinator) {
        coordinator.session.invalidateAndCancel()
        view.configuration.userContentController.removeScriptMessageHandler(forName: "healthopsAccount", contentWorld: .page)
        view.navigationDelegate = nil
        view.stopLoading()
    }

    @MainActor final class Coordinator: NSObject, WKNavigationDelegate, WKScriptMessageHandlerWithReply {
        let browser: WorkspaceBrowser
        let session: URLSession = {
            let config = URLSessionConfiguration.ephemeral
            config.httpCookieStorage = nil
            config.urlCache = nil
            return URLSession(configuration: config, delegate: NoRedirect(), delegateQueue: nil)
        }()
        init(_ browser: WorkspaceBrowser) { self.browser = browser }

        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            guard let url = action.request.url else { decisionHandler(.cancel); return }
            if browser.account == nil && url.scheme == "https" && url.host == WorkspaceBrowser.classroom.host ||
                browser.account != nil && url.absoluteString.split(separator: "#").first.map(String.init) == BundledWorkspace.index.absoluteString {
                decisionHandler(.allow)
            } else {
                decisionHandler(.cancel)
                if action.navigationType == .linkActivated && url.scheme == "https" {
                    UIApplication.shared.open(url)
                }
            }
        }

        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            if (error as NSError).code != NSURLErrorCancelled { browser.failed(error.localizedDescription) }
        }

        func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { browser.failed("Reopen the workspace to continue.") }

        func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage,
                                   replyHandler: @escaping (Any?, String?) -> Void) {
            guard message.frameInfo.isMainFrame, let account = browser.account,
                  browser.model.identity.current == account, let token = browser.model.currentToken(),
                  let args = message.body as? [String: Any], let path = args["path"] as? String,
                  let parts = URLComponents(string: path), parts.scheme == nil, parts.host == nil,
                  let url = URLComponents(url: account.serverURL.appendingPathComponent(parts.path),
                                          resolvingAgainstBaseURL: false)
            else { replyHandler(nil, "Reconnect the account in Setup."); return }
            let body = args["body"] as? [String: Any]
            let reads = ["/v1/me", "/v1/journal/events", "/v1/journal/days", "/v1/tools/daily-summary", "/v1/knowledge/project-source"]
            guard body == nil ? reads.contains(parts.path) : parts.path == "/v1/assistant/ask"
            else { replyHandler(nil, "Unsupported workspace request."); return }
            var destination = url
            destination.percentEncodedQuery = parts.percentEncodedQuery
            guard let target = destination.url else { replyHandler(nil, "Invalid request."); return }
            var request = URLRequest(url: target, timeoutInterval: 150)
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
            if let body {
                request.httpMethod = "POST"
                request.setValue("application/json", forHTTPHeaderField: "Content-Type")
                request.setValue(account.user.dataMode, forHTTPHeaderField: "X-HealthOps-Data-Kind")
                do { request.httpBody = try JSONSerialization.data(withJSONObject: body) }
                catch { replyHandler(nil, "Invalid question."); return }
            }
            Task {
                do {
                    let (data, response) = try await session.data(for: request)
                    guard browser.model.identity.current == account, let http = response as? HTTPURLResponse
                    else { replyHandler(nil, "The account changed."); return }
                    var headers = [String: String]()
                    for name in ["Retry-After", "Server-Timing", "X-Request-ID"] {
                        headers[name] = http.value(forHTTPHeaderField: name)
                    }
                    replyHandler(["status": http.statusCode, "text": String(decoding: data, as: UTF8.self), "headers": headers], nil)
                } catch { replyHandler(nil, error.localizedDescription) }
            }
        }
    }
}

/// Supply the same files and module imports as the web gateway, entirely from the app bundle.
final class BundledWorkspace: NSObject, WKURLSchemeHandler {
    static let index = URL(string: "healthops://workspace/index.html")!
    private let types = ["index.html": "text/html", "styles.css": "text/css", "app.js": "text/javascript",
                         "domain.js": "text/javascript", "body-map.js": "text/javascript"]

    func webView(_ webView: WKWebView, start task: WKURLSchemeTask) {
        guard let url = task.request.url, url.host == Self.index.host,
              let mime = types[url.lastPathComponent],
              let file = Bundle.main.url(forResource: url.lastPathComponent, withExtension: nil, subdirectory: "static")
        else { task.didFailWithError(URLError(.fileDoesNotExist)); return }
        do {
            let data = try Data(contentsOf: file)
            task.didReceive(URLResponse(url: url, mimeType: mime, expectedContentLength: data.count, textEncodingName: "utf-8"))
            task.didReceive(data)
            task.didFinish()
        } catch { task.didFailWithError(error) }
    }

    func webView(_ webView: WKWebView, stop task: WKURLSchemeTask) {}
}

private final class NoRedirect: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}
