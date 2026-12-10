const operations = new Set(["transcribe", "dialogue", "speak"]);

export async function POST(
  request: Request,
  { params }: { params: Promise<{ operation: string }> },
) {
  if (request.headers.get("X-Awaaz-Shared-Speech") !== "1") {
    return Response.json({ detail: "Shared speech request rejected" }, { status: 403 });
  }
  const { operation } = await params;
  const url = process.env.SHARED_SPEECH_URL;
  const token = process.env.SPEECH_TEAM_TOKEN;
  if (!operations.has(operation) || !url || !token) {
    return Response.json({ detail: "Shared speech endpoint unavailable" }, { status: 404 });
  }

  try {
    const headers = new Headers({ Authorization: `Bearer ${token}` });
    const contentType = request.headers.get("content-type");
    if (contentType) headers.set("Content-Type", contentType);

    const options = {
      method: "POST",
      headers,
      body: request.body,
      duplex: "half",
      redirect: "error",
      signal: AbortSignal.timeout(120_000),
    } as const;
    const upstream = await fetch(new URL(operation, url), options);
    const responseHeaders = new Headers({ "Cache-Control": "no-store" });
    const upstreamType = upstream.headers.get("content-type");
    if (upstreamType) responseHeaders.set("Content-Type", upstreamType);
    return new Response(upstream.body, { status: upstream.status, headers: responseHeaders });
  } catch {
    return Response.json({ detail: "Shared speech service unavailable" }, { status: 502 });
  }
}
