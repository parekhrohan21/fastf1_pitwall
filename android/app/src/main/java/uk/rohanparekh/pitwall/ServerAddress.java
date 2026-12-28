package uk.rohanparekh.pitwall;

import java.net.URI;
import java.net.URISyntaxException;
import java.util.Locale;

/**
 * Rules for the Pit Wall server address. No Android classes, so it runs in plain unit tests.
 *
 * <p>Plain http is allowed only for computers on the local network (a server started with
 * {@code streamlit run app.py} at home). Everything else must use https, because the network
 * security config cannot express "private addresses only" and therefore allows http as a whole.
 */
final class ServerAddress {
    private ServerAddress() {}

    /** The address typed by the user as a full URL ending in "/", or null when it is not acceptable. */
    static String normalise(String typed) {
        if (typed == null) return null;
        String text = typed.trim();
        if (text.isEmpty()) return null;
        if (!text.contains("://")) {
            URI guess = parse("http://" + text);
            if (guess == null) return null;
            text = (isLocal(guess.getHost()) ? "http://" : "https://") + text;
        }
        URI uri = parse(text);
        if (uri == null || uri.getUserInfo() != null) return null;
        String scheme = uri.getScheme().toLowerCase(Locale.ROOT);
        String host = uri.getHost().toLowerCase(Locale.ROOT);
        if (!scheme.equals("https") && !(scheme.equals("http") && isLocal(host))) return null;
        String path = uri.getRawPath() == null ? "" : uri.getRawPath();
        if (!path.endsWith("/")) path += "/";
        return scheme + "://" + host + (uri.getPort() == -1 ? "" : ":" + uri.getPort()) + path;
    }

    /** Whether a page belongs in the app; anything else is handed to the phone's browser. */
    static boolean opensInApp(String server, String target) {
        URI s = parse(server);
        URI t = parse(target);
        if (s == null || t == null) return false;
        if (s.getScheme().equalsIgnoreCase(t.getScheme()) && s.getHost().equalsIgnoreCase(t.getHost())
                && port(s) == port(t)) return true;
        // Streamlit Community Cloud sends every new visitor through share.streamlit.io and back
        return s.getHost().toLowerCase(Locale.ROOT).endsWith(".streamlit.app")
                && t.getScheme().equalsIgnoreCase("https")
                && t.getHost().equalsIgnoreCase("share.streamlit.io");
    }

    /** Localhost, private IPv4 ranges, ".local" names and single-word names such as "macbook". */
    static boolean isLocal(String host) {
        if (host == null || host.isEmpty()) return false;
        String h = host.toLowerCase(Locale.ROOT);
        if (h.endsWith(".local") || h.endsWith(".localhost")) return true;
        if (h.matches("\\d{1,3}(\\.\\d{1,3}){3}")) {
            String[] parts = h.split("\\.");
            int[] n = new int[4];
            for (int i = 0; i < 4; i++) {
                n[i] = Integer.parseInt(parts[i]);
                if (n[i] > 255) return false;
            }
            return n[0] == 10 || n[0] == 127 || (n[0] == 192 && n[1] == 168)
                    || (n[0] == 172 && n[1] >= 16 && n[1] <= 31) || (n[0] == 169 && n[1] == 254);
        }
        return h.matches("[a-z]([a-z0-9-]*[a-z0-9])?");
    }

    private static int port(URI uri) {
        if (uri.getPort() != -1) return uri.getPort();
        return uri.getScheme().equalsIgnoreCase("https") ? 443 : 80;
    }

    private static URI parse(String text) {
        try {
            URI uri = new URI(text);
            return uri.getScheme() == null || uri.getHost() == null ? null : uri;
        } catch (URISyntaxException e) {
            return null;
        }
    }
}
