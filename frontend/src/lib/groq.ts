const GROQ_CHAT_URL = 'https://api.groq.com/openai/v1/chat/completions';

export type GroqChatMessage = {
  role: 'system' | 'user' | 'assistant';
  content: string;
};

export type GroqChatCompletionResponse = {
  choices?: Array<{ message?: { content?: string } }>;
  error?: { message?: string };
};

/**
 * Generates a professional reply for a contact form message using Groq's OpenAI-compatible API.
 * Uses VITE_GROQ_API_KEY. Prefer a backend proxy in production to avoid exposing keys.
 */
export async function generateContactAiResponse(userMessage: string): Promise<string> {
  const apiKey = import.meta.env.VITE_GROQ_API_KEY as string | undefined;
  if (!apiKey?.trim()) {
    throw new Error(
      'Groq API key is not configured. Add VITE_GROQ_API_KEY to your environment (see .env.example).'
    );
  }

  const model =
    (import.meta.env.VITE_GROQ_MODEL as string | undefined)?.trim() ||
    'llama-3.3-70b-versatile';

  const system = [
    'You are the contact team for Deepshield, a professional deepfake detection and media integrity product.',
    'Write a warm, helpful, concise reply to the visitor. Address them by name if it appears in the message.',
    'Do not say you are a generic AI language model with no feelings; speak as Deepshield on behalf of the team.',
    'Always end the email with exactly this closing (use this line break):',
    'Best regards,',
    'Deepshield',
    'Do not use "[AI Assistant]" or any other sign-off name.',
  ].join(' ');

  const userContent = `The visitor submitted this (may include name, email, and message):\n\n${userMessage}\n\nGenerate the reply body only; finish with the required Deepshield sign-off.`;

  const res = await fetch(GROQ_CHAT_URL, {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${apiKey}`,
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      model,
      messages: [
        { role: 'system', content: system },
        { role: 'user', content: userContent },
      ],
      temperature: 0.6,
      max_tokens: 1024,
    }),
  });

  let data: GroqChatCompletionResponse;
  try {
    data = (await res.json()) as GroqChatCompletionResponse;
  } catch {
    throw new Error(`Groq request failed (${res.status})`);
  }

  if (!res.ok) {
    const msg = data.error?.message || `Groq request failed (${res.status})`;
    throw new Error(msg);
  }

  const text = data.choices?.[0]?.message?.content?.trim();
  if (!text) {
    throw new Error('Groq returned an empty response');
  }

  return text;
}
