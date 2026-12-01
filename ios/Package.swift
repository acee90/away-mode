// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "AwayModeCore",
    platforms: [.macOS(.v14), .iOS(.v17)],
    targets: [
        .target(name: "AwayModeCore", path: "Shared"),
        .testTarget(name: "AwayModeCoreTests", dependencies: ["AwayModeCore"], path: "Tests")
    ]
)
