package uk.rohanparekh.pitwall;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class ServerAddressTest {
    @Test
    public void picksTheSchemeWhenNoneIsTyped() {
        assertEquals("http://192.168.1.20:8501/", ServerAddress.normalise(" 192.168.1.20:8501 "));
        assertEquals("http://macbook.local:8501/", ServerAddress.normalise("MacBook.local:8501"));
        assertEquals("http://localhost:8501/", ServerAddress.normalise("localhost:8501"));
        assertEquals("https://pitwall.streamlit.app/", ServerAddress.normalise("pitwall.streamlit.app"));
    }

    @Test
    public void keepsASubPathAndDropsTheQuery() {
        assertEquals("https://example.com/f1/", ServerAddress.normalise("https://example.com/f1?x=1#top"));
    }

    @Test
    public void plainHttpIsOnlyForTheLocalNetwork() {
        assertNull(ServerAddress.normalise("http://example.com"));
        assertNull(ServerAddress.normalise("http://8.8.8.8:8501"));
        assertNull(ServerAddress.normalise("http://172.32.0.1"));
        assertNull(ServerAddress.normalise("http://192.168.1.20.example.com"));
        assertEquals("http://172.16.0.1/", ServerAddress.normalise("http://172.16.0.1"));
        assertEquals("http://10.0.2.2:8501/", ServerAddress.normalise("http://10.0.2.2:8501"));
    }

    @Test
    public void rejectsAnythingThatIsNotAWebAddress() {
        for (String bad : new String[] {null, "", "  ", "javascript:alert(1)", "file:///sdcard/x", "ftp://10.0.0.1",
                "https://", "https://user:pw@example.com", "two words", "intent://x"}) {
            assertNull(String.valueOf(bad), ServerAddress.normalise(bad));
        }
    }

    @Test
    public void onlyTheServersOwnPagesOpenInTheApp() {
        String server = "https://pitwall.example.com/";
        assertTrue(ServerAddress.opensInApp(server, "https://pitwall.example.com/media/x.csv"));
        assertTrue(ServerAddress.opensInApp(server, "https://pitwall.example.com:443/"));
        assertFalse(ServerAddress.opensInApp(server, "http://pitwall.example.com/"));
        assertFalse(ServerAddress.opensInApp(server, "https://rohanparekh.uk/"));
        assertFalse(ServerAddress.opensInApp(server, "https://pitwall.example.com.evil.test/"));
        assertFalse(ServerAddress.opensInApp(server, "https://share.streamlit.io/-/auth/app"));
        assertFalse(ServerAddress.opensInApp(server, "mailto:someone@example.com"));
    }

    @Test
    public void communityCloudSignInHopStaysInTheApp() {
        String server = "https://pitwall.streamlit.app/";
        assertTrue(ServerAddress.opensInApp(server, "https://share.streamlit.io/-/auth/app?x=1"));
        assertFalse(ServerAddress.opensInApp(server, "https://other.streamlit.app/"));
    }
}
