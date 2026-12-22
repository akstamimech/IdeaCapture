package app.ideacapture

import org.junit.Assert.assertEquals
import org.junit.Test

class GraphPathsTest {
    @Test
    fun uploadPathPutsFileInsideTheVaultFolder() {
        assertEquals(
            "https://graph.microsoft.com/v1.0/me/drive/root:/Idea%20Vault/thoughts/2026/12/2026-12-16_204507_a-b.md:/content" +
                "?@microsoft.graph.conflictBehavior=rename",
            GraphPaths.uploadUrl("thoughts/2026/12/2026-12-16_204507_a-b.md"),
        )
    }

    @Test
    fun specialCharactersAreEncodedPerSegment() {
        assertEquals(
            "https://graph.microsoft.com/v1.0/me/drive/root:/Idea%20Vault/x/a%2Bb%23c.md:/content" +
                "?@microsoft.graph.conflictBehavior=rename",
            GraphPaths.uploadUrl("x/a+b#c.md"),
        )
    }
}

class GraphPathsMoreTest {
    @Test
    fun failAndReplaceUploads() {
        assertEquals(
            "https://graph.microsoft.com/v1.0/me/drive/root:/Idea%20Vault/checkins/daily/2026/12/2026-12-22.md:/content" +
                "?@microsoft.graph.conflictBehavior=fail",
            GraphPaths.uploadUrl("checkins/daily/2026/12/2026-12-22.md", "fail"),
        )
    }

    @Test
    fun itemAndDeltaAddresses() {
        assertEquals("https://graph.microsoft.com/v1.0/me/drive/root:/Idea%20Vault/thoughts/a%20b%23.md",
            GraphPaths.itemUrl("thoughts/a b#.md"))
        assertEquals("https://graph.microsoft.com/v1.0/me/drive/root:/Idea%20Vault:/delta", GraphPaths.DELTA)
        assertEquals("https://graph.microsoft.com/v1.0/me/drive/items/AB!12/content", GraphPaths.contentById("AB!12"))
    }

    @Test
    fun vaultRelativePathFromParentReference() {
        assertEquals("thoughts/2026/12/a.md", GraphPaths.relativePath("/drive/root:/Idea Vault/thoughts/2026/12", "a.md"))
        assertEquals("vault.json", GraphPaths.relativePath("/drive/root:/Idea Vault", "vault.json"))
        assertEquals("thoughts/a.md", GraphPaths.relativePath("/drive/root:/Idea%20Vault/thoughts", "a.md"))
        assertEquals(null, GraphPaths.relativePath("/drive/root:/Documents", "a.md"))
        assertEquals(null, GraphPaths.relativePath("/drive/root:", "Idea Vault"))
    }
}
