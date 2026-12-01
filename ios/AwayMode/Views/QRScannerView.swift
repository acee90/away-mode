import AVFoundation
import SwiftUI

struct QRScannerView: View {
    let scanned: (String) -> Void
    @Environment(\.dismiss) private var dismiss
    @Environment(\.openURL) private var openURL
    @State private var permission = AVCaptureDevice.authorizationStatus(for: .video)
    @State private var error: String?

    var body: some View {
        NavigationStack {
            Group {
                if let error {
                    ContentUnavailableView("카메라를 사용할 수 없습니다", systemImage: "camera", description: Text(error))
                } else if permission == .authorized {
                    CameraPreview(scanned: scanned) { error = $0 }
                        .overlay(alignment: .bottom) {
                            Text("PC에 표시된 QR 코드를 비추세요.").font(.callout)
                                .padding().background(.regularMaterial, in: Capsule()).padding()
                        }
                } else if permission == .notDetermined {
                    ProgressView().task {
                        _ = await AVCaptureDevice.requestAccess(for: .video)
                        permission = AVCaptureDevice.authorizationStatus(for: .video)
                    }
                } else {
                    ContentUnavailableView {
                        Label("카메라 접근이 필요합니다", systemImage: "camera")
                    } description: {
                        Text("설정에서 카메라를 허용하거나 PC 연결 화면에 릴레이 주소를 직접 입력하세요.")
                    } actions: {
                        Button("iOS 설정 열기") { openURL(URL(string: UIApplication.openSettingsURLString)!) }
                    }
                }
            }
            .navigationTitle("QR 코드 스캔").navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("닫기") { dismiss() } } }
        }
    }
}

private struct CameraPreview: UIViewControllerRepresentable {
    let scanned: (String) -> Void
    let failed: (String) -> Void

    func makeUIViewController(context: Context) -> ScannerController {
        let controller = ScannerController()
        controller.scanned = scanned
        controller.failed = failed
        return controller
    }
    func updateUIViewController(_ controller: ScannerController, context: Context) {}
}

private final class ScannerController: UIViewController, AVCaptureMetadataOutputObjectsDelegate {
    var scanned: ((String) -> Void)?
    var failed: ((String) -> Void)?
    private let session = AVCaptureSession()
    private let queue = DispatchQueue(label: "AwayMode.camera")
    private var preview: AVCaptureVideoPreviewLayer?
    private var finished = false

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .black
        let session = session
        guard let device = AVCaptureDevice.default(for: .video),
              let input = try? AVCaptureDeviceInput(device: device), session.canAddInput(input) else {
            DispatchQueue.main.async { self.failed?("릴레이 주소를 직접 입력해 연결할 수 있습니다.") }
            return
        }
        session.addInput(input)
        let output = AVCaptureMetadataOutput()
        guard session.canAddOutput(output) else {
            DispatchQueue.main.async { self.failed?("QR 코드를 읽을 수 없습니다. 릴레이 주소를 직접 입력하세요.") }
            return
        }
        session.addOutput(output)
        guard output.availableMetadataObjectTypes.contains(.qr) else {
            DispatchQueue.main.async { self.failed?("이 카메라에서는 QR 인식을 지원하지 않습니다.") }
            return
        }
        output.setMetadataObjectsDelegate(self, queue: .main)
        output.metadataObjectTypes = [.qr]
        let layer = AVCaptureVideoPreviewLayer(session: session)
        layer.videoGravity = .resizeAspectFill
        view.layer.addSublayer(layer)
        preview = layer
    }

    override func viewDidAppear(_ animated: Bool) {
        super.viewDidAppear(animated)
        guard preview != nil else { return }
        let session = session
        queue.async { session.startRunning() }
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        preview?.frame = view.bounds
    }

    override func viewDidDisappear(_ animated: Bool) {
        super.viewDidDisappear(animated)
        let session = session
        queue.async { if session.isRunning { session.stopRunning() } }
    }

    func metadataOutput(_ output: AVCaptureMetadataOutput, didOutput objects: [AVMetadataObject], from connection: AVCaptureConnection) {
        guard !finished, let value = (objects.first as? AVMetadataMachineReadableCodeObject)?.stringValue else { return }
        finished = true
        scanned?(value)
    }
}
