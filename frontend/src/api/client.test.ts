import { describe, expect, it, vi } from "vitest";
import { ApiError, checkDocument, createApi, fileToBase64 } from "./client";

function fetchReturning(status: number, body: unknown) {
  return vi.fn().mockResolvedValue({
    ok: status < 400,
    status,
    text: async () => (body === undefined ? "" : JSON.stringify(body)),
  });
}

describe("api client", () => {
  it("sends the token and builds the cards URL with include_audio", async () => {
    const fetchImpl = fetchReturning(200, { cards: [] });
    const api = createApi({
      baseUrl: "https://api.test/v1/",
      getToken: async () => "tok",
      fetchImpl,
    });
    await api.listCards("s 1", "technical");
    const [url, init] = fetchImpl.mock.calls[0]!;
    expect(url).toBe(
      "https://api.test/v1/sessions/s%201/tabs/technical/cards?include_audio=true",
    );
    expect(init.headers.Authorization).toBe("tok");
  });

  it("renames with PATCH {title} and deletes with DELETE and no body, both on the session path", async () => {
    const fetchImpl = fetchReturning(200, { session_id: "s 1", title: "Acme" });
    const api = createApi({
      baseUrl: "https://api.test/v1",
      getToken: async () => "tok",
      fetchImpl,
    });
    await api.renameSession("s 1", "Acme");
    const [url, init] = fetchImpl.mock.calls[0]!;
    expect(url).toBe("https://api.test/v1/sessions/s%201");
    expect(init.method).toBe("PATCH");
    expect(JSON.parse(init.body)).toEqual({ title: "Acme" });
    const gone = fetchReturning(202, { session_id: "s 1", status: "deleting" });
    const del = createApi({
      baseUrl: "https://api.test/v1",
      getToken: async () => "tok",
      fetchImpl: gone,
    });
    expect(await del.deleteSession("s 1")).toEqual({
      session_id: "s 1",
      status: "deleting",
    });
    const [delUrl, delInit] = gone.mock.calls[0]!;
    expect(delUrl).toBe("https://api.test/v1/sessions/s%201");
    expect(delInit.method).toBe("DELETE");
    expect(delInit.body).toBeUndefined();
  });
  it("creates a session from pasted text or from a file", async () => {
    const fetchImpl = fetchReturning(202, { session_id: "s" });
    const api = createApi({
      baseUrl: "https://api.test",
      getToken: async () => "t",
      fetchImpl,
    });
    await api.createSession(
      { text: "We need Go." },
      { jobTitle: " SRE ", company: "" },
    );
    expect(JSON.parse(fetchImpl.mock.calls[0]![1].body)).toEqual({
      jd_text: "We need Go.",
      job_title: "SRE",
    });
    await api.createSession({ file: new File(["hi"], "jd.txt") });
    expect(JSON.parse(fetchImpl.mock.calls[1]![1].body)).toEqual({
      filename: "jd.txt",
      content_base64: "aGk=",
    });
  });

  it("turns an error body into an ApiError and reports 401", async () => {
    const onUnauthorized = vi.fn();
    const api = createApi({
      baseUrl: "https://api.test",
      getToken: async () => "t",
      fetchImpl: fetchReturning(401, { error: "missing user identity" }),
      onUnauthorized,
    });
    await expect(api.listSessions()).rejects.toEqual(
      new ApiError(401, "missing user identity"),
    );
    expect(onUnauthorized).toHaveBeenCalled();
  });

  it("accepts a list or {sessions} from GET /sessions", async () => {
    const row = {
      session_id: "s",
      job_title: "",
      company: "",
      last_active_at: "",
    };
    for (const body of [[row], { sessions: [row] }]) {
      const api = createApi({
        baseUrl: "https://api.test",
        getToken: async () => "t",
        fetchImpl: fetchReturning(200, body),
      });
      expect(await api.listSessions()).toEqual([row]);
    }
  });

  it("posts to the retry route with the token and no body", async () => {
    const fetchImpl = fetchReturning(202, {
      session_id: "s 1",
      tabs: ["company"],
      status: "provisioning",
    });
    const api = createApi({
      baseUrl: "https://api.test/v1",
      getToken: async () => "tok",
      fetchImpl,
    });
    const out = await api.retryTab("s 1", "company");
    const [url, init] = fetchImpl.mock.calls[0]!;
    expect(url).toBe("https://api.test/v1/sessions/s%201/tabs/company/retry");
    expect(init.method).toBe("POST");
    expect(init.body).toBeUndefined();
    expect(init.headers.Authorization).toBe("tok");
    expect(init.headers["Content-Type"]).toBeUndefined();
    expect(out.tabs).toEqual(["company"]);
  });

  it("sends DELETE /profile with the token and no body", async () => {
    const fetchImpl = fetchReturning(202, { status: "deleting" });
    const api = createApi({
      baseUrl: "https://api.test/v1",
      getToken: async () => "tok",
      fetchImpl,
    });
    expect(await api.deleteProfile()).toEqual({ status: "deleting" });
    const [url, init] = fetchImpl.mock.calls[0]!;
    expect(url).toBe("https://api.test/v1/profile");
    expect(init.method).toBe("DELETE");
    expect(init.body).toBeUndefined();
    expect(init.headers.Authorization).toBe("tok");
  });

  it("reports a 409 from the retry route as an ApiError", async () => {
    const api = createApi({
      baseUrl: "https://api.test",
      getToken: async () => "t",
      fetchImpl: fetchReturning(409, {
        error: "only a failed tab can be retried",
      }),
    });
    await expect(api.retryTab("s1", "technical")).rejects.toEqual(
      new ApiError(409, "only a failed tab can be retried"),
    );
  });

  it("posts the recording to the presigned form with every field first and the file last, without a token", async () => {
    const fetchImpl = vi.fn().mockResolvedValue({ ok: true, status: 204 });
    const api = createApi({
      baseUrl: "https://api.test",
      getToken: async () => "secret",
      fetchImpl,
    });
    const blob = new Blob(["a"], { type: "audio/webm" });
    await api.uploadRecording(
      {
        attempt_id: "a",
        upload: {
          method: "POST",
          url: "https://s3.test/b",
          fields: { key: "k", policy: "p" },
          expires_in: 300,
        },
        limits: { max_bytes: 1, max_seconds: 1 },
      },
      blob,
    );
    const [url, init] = fetchImpl.mock.calls[0]!;
    expect(url).toBe("https://s3.test/b");
    expect(init.headers).toBeUndefined();
    expect([...(init.body as FormData).keys()]).toEqual([
      "key",
      "policy",
      "file",
    ]);
  });

  it("checks document type and size before upload", () => {
    expect(checkDocument({ name: "cv.PDF", size: 10 })).toBeNull();
    expect(checkDocument({ name: "cv.png", size: 10 })).toMatch(
      /PDF, DOCX or TXT/,
    );
    expect(
      checkDocument({ name: "cv.pdf", size: 4 * 1024 * 1024 + 1 }),
    ).toMatch(/4 MB/);
  });

  it("base64 encodes files", async () => {
    expect(await fileToBase64(new Blob(["hello"]))).toBe("aGVsbG8=");
  });
});
