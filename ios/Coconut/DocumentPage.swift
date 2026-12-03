import SwiftUI
import WebKit

/// A document of the Library in a closed web view: an HTML page, or a Markdown page that page.js turns into HTML.
///
/// Coconut owns the style of the page and the bot owns its structure. The page gets the design tokens of Coconut as
/// CSS variables, an article stylesheet with the system font, d3 and Observable Plot, and the blocks of page.js: the
/// lead, callouts, metrics, tables, charts and Mermaid diagrams. Mermaid is large, so only a page with a diagram
/// loads it. `coconut.palette` gives a script the six chart colors of the current appearance. A photo that a bot
/// saved on the Mac (`coconut-file://`) loads through the app. The content security policy blocks every load from
/// the network, and the web view keeps no data. A web link opens in the browser after the person agrees. The Mac checks the
/// same rules when the bot saves the page (backend/coconut/documents.py).
@MainActor
struct DocumentPage {
    let document: BotDocument
    let meta: String
    /// The quiet line under the meta line of a page that the person shares with a team, or nil.
    var shared: String? = nil
    let content: String
    /// A web link that the person tapped. The view asks before it opens the link.
    let openLink: (URL) -> Void
    /// Whether the large title of the page has scrolled out of sight (page.js), so the bar shows the title.
    var titleHidden: (Bool) -> Void = { _ in }
    @Environment(\.colorScheme) private var colorScheme

    func makeCoordinator() -> Coordinator { Coordinator() }

    private func makeWebView(_ coordinator: Coordinator) -> WKWebView {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        configuration.setURLSchemeHandler(MacFiles(), forURLScheme: "coconut-file")
        #if os(iOS)
        configuration.dataDetectorTypes = []
        #endif
        let view = WKWebView(frame: .zero, configuration: configuration)
        view.navigationDelegate = coordinator
        configuration.userContentController.add(coordinator, name: "coconutTitle")
        // A photo that failed while the Mac was away loads again when it connects.
        coordinator.reconnect = NotificationCenter.default.addObserver(forName: .coconutMacConnected, object: nil,
                                                                       queue: .main) { [weak view] _ in
            MainActor.assumeIsolated {
                view?.evaluateJavaScript("window.coconutRetryPhotos && coconutRetryPhotos()")
            }
        }
        #if os(iOS)
        view.isOpaque = false
        view.backgroundColor = .clear
        view.scrollView.backgroundColor = .clear
        #else
        // A Mac web view draws a white page under the document unless it is told not to.
        view.setValue(false, forKey: "drawsBackground")
        view.underPageBackgroundColor = .clear
        #endif
        view.allowsLinkPreview = false
        return view
    }

    private func update(_ view: WKWebView, _ coordinator: Coordinator) {
        coordinator.openLink = openLink
        coordinator.titleHidden = titleHidden
        // A new version, another header or another appearance draws the page again, so the colors of a script follow.
        let state = [document.id, String(document.version), meta, shared ?? "", colorScheme == .dark ? "dark" : "light"]
        guard coordinator.loaded != state else { return }
        coordinator.loaded = state
        // The libraries and the tokens run before the page, and the blocks after it. A user script of the app is
        // outside the content security policy of the page, which allows only the inline scripts of the bot.
        let scripts = view.configuration.userContentController
        scripts.removeAllUserScripts()
        for script in Self.scripts(diagrams: content.lowercased().contains("mermaid")) { scripts.addUserScript(script) }
        let markdown = !document.isPage
        view.loadHTMLString(Self.html(title: document.title, meta: meta, shared: shared,
                                      content: markdown ? BotDocument.body(content) : content, markdown: markdown),
                            baseURL: nil)
    }

    final class Coordinator: NSObject, WKNavigationDelegate, WKScriptMessageHandler {
        var loaded: [String]?
        var openLink: ((URL) -> Void)?
        var titleHidden: ((Bool) -> Void)?
        nonisolated(unsafe) var reconnect: NSObjectProtocol?

        deinit { if let reconnect { NotificationCenter.default.removeObserver(reconnect) } }

        func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
            if let hidden = message.body as? Bool { titleHidden?(hidden) }
        }

        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy {
            // The page itself loads once. A web link goes to the view, which asks the person first, because a script
            // can also activate a link. Nothing else navigates.
            if action.navigationType == .other, action.request.url?.absoluteString == "about:blank" { return .allow }
            if action.navigationType == .linkActivated, let url = action.request.url,
               ["https", "http"].contains(url.scheme?.lowercased() ?? "") {
                await MainActor.run { openLink?(url) }
            }
            return .cancel
        }
    }

    static func html(title: String, meta: String, shared: String? = nil, content: String, markdown: Bool = false) -> String {
        // A Markdown page travels as JSON text in a data block. "</" cannot end the block early.
        let body = markdown ? "<script type=\"application/json\" id=\"coconut-markdown\">"
            + ((try? String(data: JSONEncoder().encode(content), encoding: .utf8)) ?? "\"\"")
                .replacingOccurrences(of: "</", with: "<\\/") + "</script>" : content
        return """
        <!doctype html>
        <html><head><meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
        <meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; \
        style-src 'unsafe-inline'; img-src data: coconut-file:; font-src 'none'; connect-src 'none'; media-src 'none'; \
        frame-src 'none'; form-action 'none'; base-uri 'none'">
        <style>\(stylesheet)</style>
        </head><body>
        <header><h1>\(escaped(title))</h1><p class="meta">\(escaped(meta))</p>\(shared.map { "<p class=\"meta shared\">\(escaped($0))</p>" } ?? "")</header>
        <main>\(body)</main>
        </body></html>
        """
    }

    /// d3, Observable Plot, marked and the tokens before the page, and page.js after it. Mermaid joins only a page that
    /// can have a diagram. Each file is read once from the app.
    static func scripts(diagrams: Bool) -> [WKUserScript] {
        let start = libraries + [tokens]
        let end = (diagrams ? [mermaid] : []) + [blocks]
        return start.compactMap { $0 }.map { WKUserScript(source: $0, injectionTime: .atDocumentStart, forMainFrameOnly: true) }
            + end.compactMap { $0 }.map { WKUserScript(source: $0, injectionTime: .atDocumentEnd, forMainFrameOnly: true) }
    }

    nonisolated private static func resource(_ name: String, _ type: String = "js") -> String? {
        Bundle.main.url(forResource: name, withExtension: type).flatMap { try? String(contentsOf: $0, encoding: .utf8) }
    }
    private static let libraries = ["d3.min", "plot.umd.min", "marked.min"].map { resource($0) }
    private static let mermaid = resource("mermaid.min")
    private static let blocks = resource("page")
    /// `coconut.palette`, the six chart colors of the current appearance.
    private static let tokens = resource("tokens")

    private static func escaped(_ text: String) -> String {
        text.replacingOccurrences(of: "&", with: "&amp;").replacingOccurrences(of: "<", with: "&lt;")
            .replacingOccurrences(of: ">", with: "&gt;")
    }


    /// The design tokens and the article stylesheet of a page, one file for the apps and the service (page.css).
    private static let stylesheet = resource("page", "css") ?? ""
}

/// Serves `coconut-file://<id>` to a page: a photo that a bot saved on the Mac, through the paired Mac.
private final class MacFiles: NSObject, WKURLSchemeHandler {
    private var stopped = Set<ObjectIdentifier>()

    func webView(_ webView: WKWebView, start task: WKURLSchemeTask) {
        guard let url = task.request.url else { return }
        let id = ObjectIdentifier(task)
        Task { @MainActor in
            let data = await PhotoLoader.shared.macFileData(url)
            guard !stopped.contains(id) else { stopped.remove(id); return }
            guard let data else {
                task.didFailWithError(URLError(.resourceUnavailable))
                return
            }
            task.didReceive(URLResponse(url: url, mimeType: nil, expectedContentLength: data.count, textEncodingName: nil))
            task.didReceive(data)
            task.didFinish()
        }
    }

    func webView(_ webView: WKWebView, stop task: WKURLSchemeTask) {
        stopped.insert(ObjectIdentifier(task))
    }
}

#if os(iOS)
extension DocumentPage: UIViewRepresentable {
    func makeUIView(context: Context) -> WKWebView { makeWebView(context.coordinator) }
    func updateUIView(_ view: WKWebView, context: Context) { update(view, context.coordinator) }
}
#else
extension DocumentPage: NSViewRepresentable {
    func makeNSView(context: Context) -> WKWebView { makeWebView(context.coordinator) }
    func updateNSView(_ view: WKWebView, context: Context) { update(view, context.coordinator) }
}
#endif
