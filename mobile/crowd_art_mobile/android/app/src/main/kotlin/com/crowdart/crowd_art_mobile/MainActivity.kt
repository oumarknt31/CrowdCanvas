package com.crowdart.crowd_art_mobile

import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaFormat
import android.media.MediaMuxer
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import java.io.File

class MainActivity : FlutterActivity() {
    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        val enc = VideoEncoder()
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "crowdart/video").setMethodCallHandler { call, result ->
            try {
                when (call.method) {
                    "start" -> { enc.start(call.argument<String>("path")!!, call.argument<Int>("width")!!,
                        call.argument<Int>("height")!!, call.argument<Int>("fps") ?: 30); result.success(null) }
                    "frame" -> { enc.frame(call.argument<ByteArray>("rgba")!!, call.argument<Int>("index")!!); result.success(null) }
                    "finish" -> { enc.finish(); result.success(null) }
                    "cancel" -> { enc.cancel(); result.success(null) }
                    else -> result.notImplemented()
                }
            } catch (e: Exception) {
                result.error(call.method, e.toString(), null)
            }
        }
    }
}

/** Offline H.264 MP4 encoder (MediaCodec + MediaMuxer); RGBA8 frames converted to YUV420 planar/semi-planar. */
class VideoEncoder {
    private var codec: MediaCodec? = null
    private var muxer: MediaMuxer? = null
    private var track = -1
    private var started = false
    private var w = 0
    private var h = 0
    private var fps = 30
    private var path = ""
    private val info = MediaCodec.BufferInfo()

    fun start(path: String, width: Int, height: Int, fps: Int) {
        this.path = path; w = width; h = height; this.fps = fps
        File(path).delete()
        val fmt = MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, w, h)
        fmt.setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatYUV420Flexible)
        fmt.setInteger(MediaFormat.KEY_BIT_RATE, 12_000_000)
        fmt.setInteger(MediaFormat.KEY_FRAME_RATE, fps)
        fmt.setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 1)
        val c = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_VIDEO_AVC)
        c.configure(fmt, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
        c.start()
        codec = c
        muxer = MediaMuxer(path, MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4)
        track = -1; started = false
    }

    fun frame(rgba: ByteArray, index: Int) {
        val c = codec ?: throw IllegalStateException("not started")
        var inIdx: Int
        do { inIdx = c.dequeueInputBuffer(10_000); drain(false) } while (inIdx < 0)
        val img = c.getInputImage(inIdx)!!
        val yP = img.planes[0]; val uP = img.planes[1]; val vP = img.planes[2]
        val yb = yP.buffer; val ub = uP.buffer; val vb = vP.buffer
        for (y in 0 until h) {
            for (x in 0 until w) {
                val i = (y * w + x) * 4
                val r = rgba[i].toInt() and 255; val g = rgba[i + 1].toInt() and 255; val b = rgba[i + 2].toInt() and 255
                yb.put(y * yP.rowStride + x * yP.pixelStride, (((66 * r + 129 * g + 25 * b + 128) shr 8) + 16).toByte())
                if (y % 2 == 0 && x % 2 == 0) {
                    val u = ((-38 * r - 74 * g + 112 * b + 128) shr 8) + 128
                    val v = ((112 * r - 94 * g - 18 * b + 128) shr 8) + 128
                    ub.put((y / 2) * uP.rowStride + (x / 2) * uP.pixelStride, u.toByte())
                    vb.put((y / 2) * vP.rowStride + (x / 2) * vP.pixelStride, v.toByte())
                }
            }
        }
        c.queueInputBuffer(inIdx, 0, w * h * 3 / 2, index * 1_000_000L / fps, 0)
        drain(false)
    }

    private fun drain(end: Boolean) {
        val c = codec ?: return
        while (true) {
            val o = c.dequeueOutputBuffer(info, if (end) 10_000 else 0)
            if (o == MediaCodec.INFO_TRY_AGAIN_LATER) { if (!end) return else continue }
            if (o == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                track = muxer!!.addTrack(c.outputFormat); muxer!!.start(); started = true; continue
            }
            if (o < 0) continue
            val buf = c.getOutputBuffer(o)!!
            if (info.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG != 0) info.size = 0
            if (info.size > 0 && started) {
                buf.position(info.offset); buf.limit(info.offset + info.size)
                muxer!!.writeSampleData(track, buf, info)
            }
            c.releaseOutputBuffer(o, false)
            if (info.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM != 0) return
        }
    }

    fun finish() {
        val c = codec ?: return
        var inIdx: Int
        do { inIdx = c.dequeueInputBuffer(10_000); drain(false) } while (inIdx < 0)
        c.queueInputBuffer(inIdx, 0, 0, 0, MediaCodec.BUFFER_FLAG_END_OF_STREAM)
        drain(true)
        c.stop(); c.release(); codec = null
        if (started) muxer?.stop()
        muxer?.release(); muxer = null
    }

    fun cancel() {
        try { codec?.stop(); codec?.release() } catch (_: Exception) {}
        try { muxer?.release() } catch (_: Exception) {}
        codec = null; muxer = null
        File(path).delete()
    }
}
