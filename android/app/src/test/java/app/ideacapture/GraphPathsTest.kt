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
