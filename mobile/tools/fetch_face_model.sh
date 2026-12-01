#!/bin/sh
# Build-time only: fetch MediaPipe's BlazeFace short-range face detector (Apache-2.0, 224 KB).
# The app bundles it; nothing is downloaded at runtime.
set -e
cd "$(dirname "$0")/models"
curl -sSfL -o blaze_face_short_range.tflite \
  https://storage.googleapis.com/mediapipe-models/face_detector/blaze_face_short_range/float16/latest/blaze_face_short_range.tflite
shasum -a 256 blaze_face_short_range.tflite
