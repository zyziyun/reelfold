import SwiftUI
import WebKit
import VisionKit
import AVFoundation

@main
struct Reelfold: App {
    var body: some Scene { WindowGroup { ReviewScreen() } }
}

final class Review: NSObject, ObservableObject, WKNavigationDelegate {
    static let home = URL(string: "https://remote.reelfold.com/")!
    let web = WKWebView(frame: .zero, configuration: {
        let configuration = WKWebViewConfiguration()
        configuration.allowsInlineMediaPlayback = true
        return configuration
    }())
    @Published var error: String?
    @Published var scanning = false
    @Published var loading = false

    override init() {
        super.init()
        web.navigationDelegate = self
        web.load(URLRequest(url: Self.home))
    }

    static func pairingURL(_ text: String) -> URL? {
        guard text.hasPrefix(home.absoluteString + "#"),
              let url = URL(string: text), url.absoluteString == text,
              let fragment = url.fragment,
              fragment.range(of: #"^[A-Za-z0-9_-]{22}\.[A-Za-z0-9_-]{43}$"#, options: .regularExpression) != nil else { return nil }
        return url
    }

    func pair(_ text: String) {
        guard scanning else { return }
        scanning = false
        guard let url = Self.pairingURL(text) else {
            error = "请扫描千剪桌面端「设置 → 手机」中的配对码。"
            return
        }
        // A fragment-only navigation would leave the running web client unpaired.
        var parts = URLComponents(url: url, resolvingAgainstBaseURL: false)!
        parts.query = "scan=" + UUID().uuidString
        if let destination = parts.url { web.load(URLRequest(url: destination)) }
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        let url = action.request.url
        guard let url, var parts = URLComponents(url: url, resolvingAgainstBaseURL: false) else {
            decisionHandler(.cancel)
            return
        }
        parts.query = nil
        decisionHandler(parts.url == Self.home || Self.pairingURL(parts.string ?? "") != nil ? .allow : .cancel)
    }
    func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) { loading = true }
    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) { loading = false }
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError failure: Error) {
        loading = false
        if (failure as NSError).code != NSURLErrorCancelled { error = "无法连接千剪，请检查网络后刷新。" }
    }
    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError failure: Error) {
        self.webView(webView, didFailProvisionalNavigation: navigation, withError: failure)
    }
    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { webView.load(URLRequest(url: Self.home)) }
}

struct Browser: UIViewRepresentable {
    let review: Review
    func makeUIView(context: Context) -> WKWebView { review.web }
    func updateUIView(_ view: WKWebView, context: Context) {}
}

struct Scanner: UIViewControllerRepresentable {
    let review: Review
    final class Coordinator: NSObject, DataScannerViewControllerDelegate {
        let review: Review
        init(_ review: Review) { self.review = review }
        func dataScanner(_ scanner: DataScannerViewController, didAdd items: [RecognizedItem], allItems: [RecognizedItem]) {
            for case .barcode(let barcode) in items {
                if let value = barcode.payloadStringValue {
                    scanner.stopScanning()
                    review.pair(value)
                    break
                }
            }
        }
    }
    func makeCoordinator() -> Coordinator { Coordinator(review) }
    func makeUIViewController(context: Context) -> DataScannerViewController {
        let scanner = DataScannerViewController(recognizedDataTypes: [.barcode(symbologies: [.qr])])
        scanner.delegate = context.coordinator
        Task { @MainActor in
            do { try scanner.startScanning() }
            catch { review.scanning = false; review.error = "无法启动相机，请稍后重试。" }
        }
        return scanner
    }
    func updateUIViewController(_ controller: DataScannerViewController, context: Context) {}
    static func dismantleUIViewController(_ controller: DataScannerViewController, coordinator: Coordinator) {
        controller.stopScanning()
    }
}

struct ReviewScreen: View {
    @StateObject private var review = Review()
    var body: some View {
        VStack(spacing: 0) {
            HStack {
                Text("千剪").font(.headline)
                if review.loading { ProgressView() }
                Spacer()
                Button { review.web.load(URLRequest(url: Review.home)) } label: {
                    Image(systemName: "arrow.clockwise").frame(width: 44, height: 44)
                }.accessibilityLabel("刷新")
                Button {
                    Task { @MainActor in
                        guard DataScannerViewController.isSupported,
                              await AVCaptureDevice.requestAccess(for: .video),
                              DataScannerViewController.isAvailable else {
                            review.error = "请在系统设置中允许千剪使用相机，再扫码配对。"
                            return
                        }
                        review.scanning = true
                    }
                } label: { Label("扫码配对", systemImage: "qrcode.viewfinder") }
            }.padding(.horizontal)
            Divider()
            Browser(review: review)
        }
        .tint(.teal)
        .sheet(isPresented: $review.scanning) {
            VStack {
                HStack { Text("扫描电脑上的千剪配对码"); Spacer(); Button("取消") { review.scanning = false } }.padding()
                Scanner(review: review)
            }
        }
        .alert("千剪", isPresented: Binding(get: { review.error != nil }, set: { if !$0 { review.error = nil } })) {
            Button("好") { review.error = nil }
        } message: { Text(review.error ?? "") }
    }
}
