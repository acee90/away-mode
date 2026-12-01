import MapKit
import SwiftUI

struct AddressSearchView: View {
    let near: HomePoint?
    let select: (HomePoint) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var query = ""
    @State private var results: [MKMapItem] = []
    @State private var activeSearch: MKLocalSearch?
    @State private var message: String?

    var body: some View {
        NavigationStack {
            List {
                if activeSearch != nil { ProgressView("주소 검색 중…") }
                if let message { Text(message).foregroundStyle(.secondary) }
                ForEach(results, id: \.self) { item in
                    Button {
                        let coordinate = item.placemark.coordinate
                        select(HomePoint(latitude: coordinate.latitude, longitude: coordinate.longitude))
                        dismiss()
                    } label: {
                        VStack(alignment: .leading, spacing: 4) {
                            Text(item.name ?? item.placemark.title ?? "검색한 위치").foregroundStyle(.primary)
                            if let address = item.placemark.title, item.name != nil, address != item.name {
                                Text(address).font(.subheadline).foregroundStyle(.secondary)
                            }
                        }
                    }
                }
            }
            .navigationTitle("주소 검색")
            .navigationBarTitleDisplayMode(.inline)
            .searchable(text: $query, placement: .navigationBarDrawer(displayMode: .always), prompt: "도로명, 지번 또는 장소 이름")
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("닫기") { dismiss() } } }
            .task(id: query) { await search(query) }
            .onDisappear { activeSearch?.cancel() }
        }
    }

    @MainActor
    private func search(_ text: String) async {
        activeSearch?.cancel()
        activeSearch = nil
        results = []
        message = nil
        let address = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !address.isEmpty else { return }
        do {
            try await Task.sleep(for: .milliseconds(450))
            let request = MKLocalSearch.Request()
            request.naturalLanguageQuery = address
            request.resultTypes = [.address, .pointOfInterest]
            if let near {
                let center = CLLocationCoordinate2D(latitude: near.latitude, longitude: near.longitude)
                request.region = MKCoordinateRegion(center: center, latitudinalMeters: 10_000, longitudinalMeters: 10_000)
            }
            let search = MKLocalSearch(request: request)
            activeSearch = search
            let response = try await search.start()
            try Task.checkCancellation()
            results = response.mapItems
            if results.isEmpty { message = "검색 결과가 없습니다. 다른 주소나 장소 이름을 입력하세요." }
        } catch {
            guard !Task.isCancelled else { return }
            message = (error as? MKError)?.code == .placemarkNotFound
                ? "검색 결과가 없습니다. 다른 주소나 장소 이름을 입력하세요."
                : "검색할 수 없습니다. 연결을 확인하거나 지도에서 위치를 정하세요."
        }
        activeSearch = nil
    }
}
