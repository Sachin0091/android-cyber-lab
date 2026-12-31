package com.cyberlab.android.rtc

import java.nio.ByteBuffer

/**
 * Copies a YUV_420_888 image (as delivered by CameraX ImageAnalysis, with arbitrary
 * row/pixel strides) into tightly-packed-per-row I420 planes as expected by WebRTC.
 * Pure function - unit tested without Android.
 */
object I420 {
    fun copy(
        width: Int,
        height: Int,
        srcY: ByteBuffer, yRowStride: Int,
        srcU: ByteBuffer, srcV: ByteBuffer, uvRowStride: Int, uvPixelStride: Int,
        dstY: ByteBuffer, dstStrideY: Int,
        dstU: ByteBuffer, dstStrideU: Int,
        dstV: ByteBuffer, dstStrideV: Int,
    ) {
        // Y plane: pixel stride is always 1 for YUV_420_888 luma
        val row = ByteArray(width)
        for (r in 0 until height) {
            srcY.position(r * yRowStride)
            srcY.get(row, 0, width)
            dstY.position(r * dstStrideY)
            dstY.put(row, 0, width)
        }
        val cw = (width + 1) / 2
        val ch = (height + 1) / 2
        if (uvPixelStride == 1) {
            val crow = ByteArray(cw)
            for (r in 0 until ch) {
                srcU.position(r * uvRowStride); srcU.get(crow, 0, cw)
                dstU.position(r * dstStrideU); dstU.put(crow, 0, cw)
                srcV.position(r * uvRowStride); srcV.get(crow, 0, cw)
                dstV.position(r * dstStrideV); dstV.put(crow, 0, cw)
            }
        } else {
            // semi-planar (NV12/NV21 style) chroma: gather every uvPixelStride-th byte
            for (r in 0 until ch) {
                val base = r * uvRowStride
                for (c in 0 until cw) {
                    val idx = base + c * uvPixelStride
                    dstU.put(r * dstStrideU + c, srcU.get(idx))
                    dstV.put(r * dstStrideV + c, srcV.get(idx))
                }
            }
        }
        srcY.rewind(); srcU.rewind(); srcV.rewind()
        dstY.rewind(); dstU.rewind(); dstV.rewind()
    }
}
