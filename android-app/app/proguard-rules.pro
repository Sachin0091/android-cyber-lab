# WebRTC uses JNI callbacks into these classes
-keep class org.webrtc.** { *; }
-dontwarn org.webrtc.**
# kotlinx.serialization
-keepattributes *Annotation*, InnerClasses
-keepclassmembers class com.cyberlab.android.** { *** Companion; }
-keepclasseswithmembers class com.cyberlab.android.** { kotlinx.serialization.KSerializer serializer(...); }
-dontwarn okhttp3.internal.platform.**
-dontwarn org.conscrypt.**
-dontwarn org.bouncycastle.**
-dontwarn org.openjsse.**
