package com.cyberlab.android

import com.cyberlab.android.core.Heartbeat
import com.cyberlab.android.core.RegisterRequest
import com.cyberlab.android.net.ApiClient
import com.cyberlab.android.net.ApiException
import com.cyberlab.android.net.CredentialProvider
import kotlinx.coroutines.test.runTest
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Before
import org.junit.Test

/** Exercises the real ApiClient against an HTTP mock of the FastAPI backend. */
class ApiClientTest {
    private lateinit var server: MockWebServer
    private val creds = object : CredentialProvider {
        override var baseUrl: String? = null
        override var deviceId: String? = "11111111-1111-1111-1111-111111111111"
        override var deviceSecret: String? = "s".repeat(43)
        override var accessToken: String? = "expired-token"
    }
    private val requests = mutableListOf<RecordedRequest>()

    @Before fun setUp() {
        server = MockWebServer()
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                requests += request
                val path = request.path ?: ""
                val auth = request.getHeader("Authorization")
                return when {
                    path.endsWith("/devices/register") ->
                        if (request.body.readUtf8().contains("ENR-GOOD"))
                            MockResponse().setResponseCode(201).setBody("""{"device_id":"d","device_secret":"x","access_token":"t1","expires_at":"2030-01-01T00:00:00Z"}""")
                        else MockResponse().setResponseCode(401).setBody("""{"detail":"Invalid or expired enrollment code"}""")
                    path.endsWith("/devices/token") -> MockResponse().setBody("""{"access_token":"fresh-token","expires_at":"2030-01-01T00:00:00Z"}""")
                    path.contains("/heartbeat") ->
                        if (auth == "Bearer fresh-token") MockResponse().setBody("""{"status":"ok","server_time":"2030-01-01T00:00:00Z","pending_commands":2}""")
                        else MockResponse().setResponseCode(401).setBody("""{"detail":"Not authenticated"}""")
                    path.endsWith("/media") -> MockResponse().setResponseCode(201).setBody(
                        """{"id":"m","original_name":"a.png","mime_type":"image/png","size_bytes":3,"status":"available","kind":"photo","created_at":"2030-01-01T00:00:00Z"}""")
                    else -> MockResponse().setResponseCode(404)
                }
            }
        }
        server.start()
        creds.baseUrl = server.url("/").toString().trimEnd('/')
    }

    @After fun tearDown() = server.shutdown()

    @Test fun registerSuccessAndFailure() = runTest {
        val api = ApiClient(creds)
        val ok = api.register(RegisterRequest("ENR-GOOD1234", "LAB-ABCDEF1234", "", "Google", "Pixel", "15", 35, "1.0"))
        assertEquals("d", ok.deviceId)
        try {
            api.register(RegisterRequest("ENR-BAD12345", "LAB-ABCDEF1234", "", "Google", "Pixel", "15", 35, "1.0"))
            fail("expected ApiException")
        } catch (e: ApiException) {
            assertEquals(401, e.code)
            assertEquals("Invalid or expired enrollment code", e.message)
        }
    }

    @Test fun expiredTokenIsRefreshedTransparently() = runTest {
        val api = ApiClient(creds)
        val res = api.heartbeat(Heartbeat(batteryLevel = 10))
        assertEquals(2, res.pendingCommands)
        assertEquals("fresh-token", creds.accessToken)
        val paths = requests.map { it.path }
        assertTrue(paths.any { it!!.endsWith("/devices/token") })
        val tokenReq = requests.first { it.path!!.endsWith("/devices/token") }
        assertTrue(tokenReq.body.readUtf8().contains("device_secret"))
    }

    @Test fun multipartUploadStreamsFile() = runTest {
        val api = ApiClient(creds.also { it.accessToken = "fresh-token" })
        val item = api.upload("a.png", "image/png", 3, "photo_picker", { "abc".byteInputStream() }, 1, 1, null)
        assertEquals("m", item.id)
        val req = requests.last { it.path!!.endsWith("/media") }
        val body = req.body.readUtf8()
        assertTrue(req.getHeader("Content-Type")!!.startsWith("multipart/form-data"))
        assertTrue(body.contains("name=\"source\"") && body.contains("photo_picker"))
        assertTrue(body.contains("filename=\"a.png\"") && body.contains("abc"))
    }
}
