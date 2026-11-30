// Dedicated receiving alias; never forwards or replies to the sender.
const maxRaw = 512 * 1024;
function hex(bytes) { return Array.from(new Uint8Array(bytes), x => x.toString(16).padStart(2, "0")).join(""); }
function base64(bytes) {
  let value = "";
  for (let i = 0; i < bytes.length; i += 8192) value += String.fromCharCode(...bytes.subarray(i, i + 8192));
  return btoa(value);
}
export default {
  async email(message, env) {
    if (!env.BOOKING_WEBHOOK_URL || !env.BOOKING_INBOUND_SECRET || message.rawSize > maxRaw) {
      message.setReject("Booking email intake unavailable or message too large");
      return;
    }
    const endpoint = new URL(env.BOOKING_WEBHOOK_URL);
    if (endpoint.protocol !== "https:" || endpoint.username || endpoint.password) throw new Error("HTTPS endpoint required");
    const raw = new Uint8Array(await new Response(message.raw).arrayBuffer());
    if (raw.length > maxRaw) { message.setReject("Booking email too large"); return; }
    const auth = message.headers.get("authentication-results") || "";
    const dmarc = /^mx\.cloudflare\.net\s*;/i.test(auth) && /(?:^|;)\s*dmarc=pass(?:\s|;|$)/i.test(auth);
    const body = JSON.stringify({recipient: message.to, raw: base64(raw), dmarc});
    const stamp = String(Math.floor(Date.now() / 1000));
    const encoder = new TextEncoder();
    const key = await crypto.subtle.importKey("raw", encoder.encode(env.BOOKING_INBOUND_SECRET), {name: "HMAC", hash: "SHA-256"}, false, ["sign"]);
    const signature = hex(await crypto.subtle.sign("HMAC", key, encoder.encode(stamp + "." + body)));
    const result = await fetch(endpoint, {method: "POST", redirect: "error", headers: {"content-type": "application/json", "x-csai-timestamp": stamp, "x-csai-signature": signature}, body});
    if (!result.ok) throw new Error("Booking intake failed: " + result.status);
    const response = await result.json();
    if (!response.accepted) message.setReject("Unknown or inactive booking address");
  }
};
