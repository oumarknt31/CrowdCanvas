import AVFoundation
import Flutter
import UIKit

@main
@objc class AppDelegate: FlutterAppDelegate, FlutterImplicitEngineDelegate {
  override func application(
    _ application: UIApplication,
    didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?
  ) -> Bool {
    return super.application(application, didFinishLaunchingWithOptions: launchOptions)
  }

  func didInitializeImplicitFlutterEngine(_ engineBridge: FlutterImplicitEngineBridge) {
    GeneratedPluginRegistrant.register(with: engineBridge.pluginRegistry)
    if let reg = engineBridge.pluginRegistry.registrar(forPlugin: "CrowdArtVideoEncoder") {
      VideoEncoder.register(with: reg)
    }
  }
}

/// Offline H.264 MP4 encoder for the assembly film (AVAssetWriter). Frames arrive as RGBA8.
class VideoEncoder: NSObject, FlutterPlugin {
  private var writer: AVAssetWriter?
  private var input: AVAssetWriterInput?
  private var adaptor: AVAssetWriterInputPixelBufferAdaptor?
  private var width = 0, height = 0, fps: Int32 = 30

  static func register(with registrar: FlutterPluginRegistrar) {
    let ch = FlutterMethodChannel(name: "crowdart/video", binaryMessenger: registrar.messenger())
    registrar.addMethodCallDelegate(VideoEncoder(), channel: ch)
  }

  func handle(_ call: FlutterMethodCall, result: @escaping FlutterResult) {
    let a = call.arguments as? [String: Any] ?? [:]
    switch call.method {
    case "start":
      do {
        let path = a["path"] as! String
        width = a["width"] as! Int
        height = a["height"] as! Int
        fps = Int32(a["fps"] as? Int ?? 30)
        let url = URL(fileURLWithPath: path)
        try? FileManager.default.removeItem(at: url)
        let w = try AVAssetWriter(outputURL: url, fileType: .mp4)
        let settings: [String: Any] = [
          AVVideoCodecKey: AVVideoCodecType.h264, AVVideoWidthKey: width, AVVideoHeightKey: height,
          AVVideoCompressionPropertiesKey: [AVVideoAverageBitRateKey: 12_000_000,
                                            AVVideoProfileLevelKey: AVVideoProfileLevelH264HighAutoLevel],
        ]
        let inp = AVAssetWriterInput(mediaType: .video, outputSettings: settings)
        inp.expectsMediaDataInRealTime = false
        let ad = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput: inp, sourcePixelBufferAttributes: [
          kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA,
          kCVPixelBufferWidthKey as String: width, kCVPixelBufferHeightKey as String: height,
        ])
        w.add(inp)
        w.startWriting()
        w.startSession(atSourceTime: .zero)
        writer = w; input = inp; adaptor = ad
        result(nil)
      } catch {
        result(FlutterError(code: "start", message: "\(error)", details: nil))
      }
    case "frame":
      guard let ad = adaptor, let inp = input, let pool = ad.pixelBufferPool,
            let data = a["rgba"] as? FlutterStandardTypedData, let idx = a["index"] as? Int else {
        result(FlutterError(code: "frame", message: "encoder not started", details: nil)); return
      }
      while !inp.isReadyForMoreMediaData { Thread.sleep(forTimeInterval: 0.002) }
      var pb: CVPixelBuffer?
      CVPixelBufferPoolCreatePixelBuffer(nil, pool, &pb)
      guard let buf = pb else { result(FlutterError(code: "frame", message: "no buffer", details: nil)); return }
      CVPixelBufferLockBaseAddress(buf, [])
      let dst = CVPixelBufferGetBaseAddress(buf)!.assumingMemoryBound(to: UInt8.self)
      let stride = CVPixelBufferGetBytesPerRow(buf)
      data.data.withUnsafeBytes { (src: UnsafeRawBufferPointer) in
        let s = src.bindMemory(to: UInt8.self)
        for y in 0..<height {
          let so = y * width * 4, d0 = y * stride
          for x in 0..<width {
            let i = so + x * 4, o = d0 + x * 4
            dst[o] = s[i + 2]; dst[o + 1] = s[i + 1]; dst[o + 2] = s[i]; dst[o + 3] = 255
          }
        }
      }
      CVPixelBufferUnlockBaseAddress(buf, [])
      ad.append(buf, withPresentationTime: CMTime(value: CMTimeValue(idx), timescale: fps))
      result(nil)
    case "finish":
      input?.markAsFinished()
      writer?.finishWriting { [weak self] in
        let err = self?.writer?.error
        self?.writer = nil; self?.input = nil; self?.adaptor = nil
        DispatchQueue.main.async {
          if let e = err { result(FlutterError(code: "finish", message: "\(e)", details: nil)) } else { result(nil) }
        }
      }
    case "cancel":
      writer?.cancelWriting(); writer = nil; input = nil; adaptor = nil
      result(nil)
    default:
      result(FlutterMethodNotImplemented)
    }
  }
}
