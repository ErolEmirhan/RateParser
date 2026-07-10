import { NextRequest, NextResponse } from "next/server";

const BACKEND_URL = process.env.PARSER_BACKEND_URL ?? "http://127.0.0.1:8765/api/parse";

export async function POST(request: NextRequest) {
  try {
    const payload = await request.json();
    const response = await fetch(BACKEND_URL, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });

    const text = await response.text();
    const contentType = response.headers.get("content-type") ?? "application/json";

    return new NextResponse(text, {
      status: response.status,
      headers: { "Content-Type": contentType }
    });
  } catch (error) {
    const message = error instanceof Error ? error.message : "Backend bağlantısı başarısız";
    return NextResponse.json(
      {
        error: "Python parser servisine ulaşılamadı.",
        detail: message
      },
      { status: 502 }
    );
  }
}
