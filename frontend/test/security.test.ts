import { describe, expect, it, vi } from "vitest";
import { allowedOrigin, parseLogin, parseQuestion } from "@/lib/security";
import { upstreamRequest } from "@/lib/upstream";

function request(body: string, headers: Record<string, string> = {}) {
  return new Request("http://127.0.0.1:3000/api/test", { method: "POST", body, headers: { "content-type": "application/json", ...headers } });
}

function rawMetadataRequest(host: string, origin: string): Request {
  return {
    headers: {
      get: (name: string) => ({ host, origin } as Record<string, string>)[name.toLowerCase()] ?? null
    }
  } as unknown as Request;
}

describe("BFF request security", () => {
  it("accepts only a canonical exact mutation origin and request Host", () => {
    expect(allowedOrigin(request("{}", { origin: "http://127.0.0.1:3000", host: "127.0.0.1:3000" }))).toBe(true);
    expect(allowedOrigin(request("{}", { origin: "https://127.0.0.1:3000", host: "127.0.0.1:3000" }))).toBe(true);
    expect(allowedOrigin(request("{}", { "sec-fetch-site": "same-origin", host: "127.0.0.1:3000" }))).toBe(true);

    for (const origin of [
      "http://evil@127.0.0.1:3000",
      "http://user:password@127.0.0.1:3000",
      "http://127.0.0.1:3000/extra",
      "http://127.0.0.1:3000/?x=1",
      "http://127.0.0.1:3000/#fragment",
      "http://127.0.0.1:3000/",
      "http://127.0.0.1:3000, http://127.0.0.1:3000",
      "not a URL",
      "https://evil.example"
    ]) {
      expect(allowedOrigin(request("{}", { origin, host: "127.0.0.1:3000" })), origin).toBe(false);
    }

    for (const host of [
      "127.0.0.1:03000",
      "127.0.0.1:0",
      "127.0.0.1:65536",
      "127.0.0.1,127.0.0.1",
      "127.0.0.1:3000, 127.0.0.1:3000",
      " 127.0.0.1:3000",
      "evil@127.0.0.1:3000",
      "127.0.0.1:3000/path"
    ]) {
      expect(allowedOrigin(rawMetadataRequest(host, "http://127.0.0.1:3000")), host).toBe(false);
    }

    expect(allowedOrigin(request("{}", { "sec-fetch-site": "cross-site", host: "127.0.0.1:3000" }))).toBe(false);
  });

  it("strictly accepts only allowlisted usernames and question-only chat bodies", async () => {
    await expect(parseLogin(request('{"username":"adv.rao"}'))).resolves.toEqual({ username: "adv.rao" });
    await expect(parseLogin(request('{"username":"admin"}'))).rejects.toThrow();
    await expect(parseLogin(request('{"username":"adv.rao","password":"x"}'))).rejects.toThrow();
    await expect(parseQuestion(request('{"question":"What is the retention period?"}'))).resolves.toEqual({ question: "What is the retention period?" });
    await expect(parseQuestion(request('{"question":"x","role":"general_counsel"}'))).rejects.toThrow();
  });

  it("requires JSON and rejects oversized or ambiguous bodies", async () => {
    await expect(parseLogin(request('{"username":"adv.rao"}', { "content-type": "text/plain" }))).rejects.toThrow();
    await expect(parseQuestion(request(JSON.stringify({ question: "x".repeat(8_193) })))).rejects.toThrow();
    await expect(parseQuestion(request('{"question":"ok"}', { "content-length": "999999" }))).rejects.toThrow();
  });

  it("accepts only the exact raw loopback upstream origin syntax", async () => {
    const rejected = [
      "http://localhost:8000",
      "https://127.0.0.1:8000",
      "http://127.0.0.1/",
      "http://127.0.0.1:8000/path",
      "http://127.0.0.1:8000?query=1",
      "http://127.0.0.1:8000#fragment",
      "http://user@127.0.0.1:8000",
      "http://user:password@127.0.0.1:8000",
      "http://127.0.0.1.:8000",
      "http://127.1:8000",
      "http://2130706433:8000",
      "http://0177.0.0.1:8000",
      "http://0x7f000001:8000",
      "http://[::1]:8000",
      "http://[::ffff:127.0.0.1]:8000",
      "http:/127.0.0.1:8000",
      "http:////127.0.0.1:8000",
      " http://127.0.0.1:8000",
      "http://127.0.0.1:8000 ",
      "http://127.0.0.1:8000\n",
      "http://127.0.0.1:0",
      "http://127.0.0.1:00",
      "http://127.0.0.1:01",
      "http://127.0.0.1:080",
      "http://127.0.0.1:65536"
    ];
    for (const origin of rejected) {
      await expect(upstreamRequest("/me", {}, origin), origin).rejects.toThrow("configuration");
    }

    const fetchMock = vi.fn().mockImplementation(async () => new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    for (const origin of ["http://127.0.0.1", "http://127.0.0.1:1", "http://127.0.0.1:80", "http://127.0.0.1:8000", "http://127.0.0.1:65535"]) {
      await expect(upstreamRequest("/me", { headers: { authorization: "Bearer test-token" } }, origin), origin).resolves.toEqual({ status: 200, data: {} });
    }
  });

  it("rejects redirects and bounds upstream responses", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("redirect", { status: 302 })));
    await expect(upstreamRequest("/me", { headers: { authorization: "Bearer test-token" } }, "http://127.0.0.1:8000")).rejects.toThrow("upstream");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("x".repeat(1_048_577), { status: 200 })));
    await expect(upstreamRequest("/me", { headers: { authorization: "Bearer test-token" } }, "http://127.0.0.1:8000")).rejects.toThrow("large");
  });

  it("times out an unresponsive upstream request", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", vi.fn((_url: string, init: RequestInit) => new Promise<Response>((_resolve, reject) => {
      init.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
    })));
    const pending = upstreamRequest("/me", { headers: { authorization: "Bearer test-token" } }, "http://127.0.0.1:8000");
    const expectation = expect(pending).rejects.toThrow("timeout");
    await vi.advanceTimersByTimeAsync(5_001);
    await expectation;
    vi.useRealTimers();
  });

  it("builds a fixed no-redirect request without forwarding ambient headers", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    await upstreamRequest("/chat", { method: "POST", headers: { authorization: "Bearer test-token" }, body: '{"question":"hello"}' }, "http://127.0.0.1:8000");
    expect(fetchMock).toHaveBeenCalledWith("http://127.0.0.1:8000/chat", expect.objectContaining({
      method: "POST",
      body: '{"question":"hello"}',
      redirect: "manual",
      cache: "no-store",
      headers: { "content-type": "application/json", authorization: "Bearer test-token" }
    }));
    const forwarded = fetchMock.mock.calls[0][1].headers;
    expect(forwarded).not.toHaveProperty("cookie");
    expect(forwarded).not.toHaveProperty("x-forwarded-for");
  });

  it("rejects unsupported paths, methods, and forwarded headers", async () => {
    await expect(upstreamRequest("/health", {}, "http://127.0.0.1:8000")).rejects.toThrow("path");
    await expect(upstreamRequest("/me", { method: "POST" }, "http://127.0.0.1:8000")).rejects.toThrow("method");
    await expect(upstreamRequest("/chat", { method: "POST", headers: { cookie: "stolen=value" }, body: "{}" }, "http://127.0.0.1:8000")).rejects.toThrow("headers");
  });
});
