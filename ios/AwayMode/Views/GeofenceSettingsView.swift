import MapKit
import SwiftUI

struct GeofenceSettingsView: View {
    let device: PairingCredentials
    @Environment(AwayModeStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    @Environment(\.openURL) private var openURL
    @State private var draft: GeofenceConfig
    @State private var camera: MapCameraPosition
    @State private var searching = false
    @State private var error: String?
    @State private var saving = false

    init(device: PairingCredentials) {
        self.device = device
        _draft = State(initialValue: device.home)
        _camera = State(initialValue: device.home.center.map { Self.camera(for: $0, radius: device.home.radius) } ?? .automatic)
    }

    private static func coordinate(_ point: HomePoint) -> CLLocationCoordinate2D {
        CLLocationCoordinate2D(latitude: point.latitude, longitude: point.longitude)
    }
    private static func camera(for point: HomePoint, radius: Double) -> MapCameraPosition {
        .region(MKCoordinateRegion(center: coordinate(point), latitudinalMeters: radius * 5, longitudinalMeters: radius * 5))
    }

    var body: some View {
        Form {
            Section {
                Button {
                    store.geofences.cancelLocation()
                    searching = true
                } label: { Label("주소 검색", systemImage: "magnifyingglass") }
                Map(position: $camera, interactionModes: [.pan, .zoom]) {
                    if let point = draft.center {
                        MapCircle(center: Self.coordinate(point), radius: draft.radius)
                            .foregroundStyle(.teal.opacity(0.18)).stroke(.teal, lineWidth: 2)
                    }
                }
                .frame(height: 240)
                .onMapCameraChange(frequency: .continuous) { context in
                    guard camera.positionedByUser else { return }
                    let coordinate = context.camera.centerCoordinate
                    if store.geofences.locating { store.geofences.cancelLocation() }
                    if store.geofences.locationError != nil { store.geofences.locationError = nil }
                    draft.center = HomePoint(latitude: coordinate.latitude, longitude: coordinate.longitude)
                }
                .overlay {
                    Image(systemName: "mappin")
                        .font(.title.bold()).foregroundStyle(.red)
                        .shadow(color: .white, radius: 1)
                        .alignmentGuide(VerticalAlignment.center) { $0[.bottom] }
                        .allowsHitTesting(false).accessibilityHidden(true)
                }
                .accessibilityLabel("집 위치 지도")
                .listRowInsets(EdgeInsets())
                Button {
                    store.geofences.currentLocation(select)
                } label: {
                    Label(store.geofences.locating ? "현재 위치 확인 중…" : "현재 위치 사용", systemImage: "location")
                }.disabled(store.geofences.locating)
                if let locationError = store.geofences.locationError { Text(locationError).font(.caption).foregroundStyle(.red) }
                VStack {
                    LabeledContent("집 반경", value: "\(Int(draft.radius))m")
                    Slider(value: $draft.radius, in: GeofenceConfig.radiusRange, step: 10)
                        .accessibilityLabel("집 반경").accessibilityValue("\(Int(draft.radius))미터")
                }
            } header: { Text("집 위치") } footer: { Text("지도를 끌어 가운데 핀을 집 위치에 맞추세요. 원은 외출과 귀가를 감지하는 범위입니다.") }
            Section {
                Toggle("위치 자동 전환 사용", isOn: $draft.enabled)
                    .onChange(of: draft.enabled) { _, enabled in
                        if enabled { store.geofences.requestAuthorization() }
                    }
                Toggle("외출 시 모니터 끄기", isOn: $draft.onExit).disabled(!draft.enabled)
                Toggle("귀가 시 모니터 켜기", isOn: $draft.onEntry).disabled(!draft.enabled)
                Toggle("전환 시 알림 받기", isOn: $draft.notify).disabled(!draft.enabled)
            }
            if !store.geofences.canMonitor {
                Section("위치 권한") {
                    Text("외출과 귀가를 감지하려면 위치 접근을 ‘항상’으로 설정하고 ‘정확한 위치’를 켜세요.")
                    if store.geofences.authorization == .notDetermined || store.geofences.authorization == .authorizedWhenInUse {
                        Button("위치 권한 요청") { store.geofences.requestAuthorization() }
                    }
                    Button("iOS 설정 열기") { openURL(URL(string: UIApplication.openSettingsURLString)!) }
                }
            }
            if UIApplication.shared.backgroundRefreshStatus != .available {
                Section { Text("백그라운드 감지를 위해 iOS 설정에서 ‘백그라운드 앱 새로 고침’을 확인하세요.").font(.callout) }
            }
            if let message = error ?? store.geofences.error(for: device.id) {
                Section { Text(message).foregroundStyle(.red) }
            }
        }
        .navigationTitle("자동화 설정")
        .navigationBarTitleDisplayMode(.inline)
        .sheet(isPresented: $searching) {
            AddressSearchView(near: draft.center, select: select)
        }
        .onDisappear { store.geofences.cancelLocation() }
        .toolbar {
            ToolbarItem(placement: .confirmationAction) {
                Button("저장") {
                    do { try store.configure(draft, id: device.id) } catch { self.error = error.localizedDescription; return }
                    saving = true
                    Task {
                        if draft.enabled && draft.notify, await !NotificationService().requestAccess() {
                            store.notice = "전환 알림을 받으려면 iOS 설정에서 Away Mode 알림을 허용하세요."
                        }
                        dismiss()
                    }
                }.disabled(saving || (draft.enabled && (draft.center == nil || (!draft.onExit && !draft.onEntry))))
            }
        }
    }

    private func select(_ point: HomePoint) {
        store.geofences.locationError = nil
        draft.center = point
        camera = Self.camera(for: point, radius: draft.radius)
    }
}
