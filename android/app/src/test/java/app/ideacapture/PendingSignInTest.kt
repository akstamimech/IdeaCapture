package app.ideacapture

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PendingSignInTest {
    private val code = OneDrive.DeviceCode("dev-123", "ABCD1234", "https://www.microsoft.com/link", 5, 2_000_000L)

    @Test
    fun survivesBeingWrittenDownAndReadBack() {
        assertEquals(code, PendingSignIn.decode(PendingSignIn.encode(code)))
    }

    @Test
    fun brokenOrEmptyTextIsNoSignIn() {
        assertNull(PendingSignIn.decode(""))
        assertNull(PendingSignIn.decode("not|enough"))
        assertNull(PendingSignIn.decode("a|b|c|five|6"))
    }

    @Test
    fun resumesOnlyBeforeTheCodeExpires() {
        assertTrue(PendingSignIn.resumable(code, now = 1_999_000L))
        assertFalse(PendingSignIn.resumable(code, now = 2_000_000L))
        assertFalse(PendingSignIn.resumable(null, now = 0L))
    }
}
