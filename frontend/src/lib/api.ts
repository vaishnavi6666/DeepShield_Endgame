// Get backend URL from environment variable or default to localhost for development
const BACKEND_URL = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8000';
const API_BASE = '/api';

interface ApiError {
  error: string;
}

interface User {
  id: number;
  name: string;
  email: string;
}

interface AuthResponse {
  id: number;
  name: string;
  email: string;
}

async function fetchApi<T>(
  endpoint: string,
  options?: RequestInit
): Promise<T> {
  const response = await fetch(`${API_BASE}${endpoint}`, {
    ...options,
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
      ...options?.headers,
    },
  });

  const data = await response.json();

  if (!response.ok) {
    throw new Error((data as ApiError).error || 'Request failed');
  }

  return data as T;
}

export const api = {
  register: async (name: string, email: string, password: string): Promise<User> => {
    return fetchApi<AuthResponse>('/auth/register', {
      method: 'POST',
      body: JSON.stringify({ name, email, password }),
    });
  },

  login: async (email: string, password: string): Promise<User> => {
    return fetchApi<AuthResponse>('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    });
  },

  logout: async (): Promise<void> => {
    await fetchApi<{ ok: boolean }>('/auth/logout', {
      method: 'POST',
    });
  },

  me: async (): Promise<User> => {
    return fetchApi<AuthResponse>('/auth/me');
  },
};

// Video prediction types and API
export interface VideoPredictionRequest {
  file: File;
  frameSamplingRate: number;
  faceFocus: boolean;
}

export interface VideoPredictionResponse {
  prediction: 'REAL' | 'FAKE';
  confidence: number;
  sequence_length: number;
  device: string;
  faces_found: number;
  total_frames_analyzed: number;
  frame_images: string[];  // Base64 encoded images
  error?: string;
}

export const predictVideo = async (
  request: VideoPredictionRequest
): Promise<VideoPredictionResponse> => {
  const formData = new FormData();
  formData.append('file', request.file);
  formData.append('sequence_length', request.frameSamplingRate.toString());
  formData.append('face_focus', request.faceFocus.toString());

  try {
    const response = await fetch(`${BACKEND_URL}/api/predict`, {
      method: 'POST',
      body: formData,
      // Don't set Content-Type header - browser will set it with boundary for multipart/form-data
    });

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({ error: 'Request failed' }));
      throw new Error(errorData.error || `Server error: ${response.status}`);
    }

    const data = await response.json();
    return data as VideoPredictionResponse;
  } catch (error) {
    if (error instanceof Error) {
      throw error;
    }
    throw new Error('Failed to connect to prediction server');
  }
};

// Audio prediction types and API
export interface AudioPredictionRequest {
  file: File;
}

export interface AudioPredictionResponse {
  prediction: 'REAL' | 'FAKE';
  confidence: number;
  model: string;
  all_scores: {
    real: number;
    fake: number;
  };
  error?: string;
}

export const predictAudio = async (
  request: AudioPredictionRequest
): Promise<AudioPredictionResponse> => {
  const formData = new FormData();
  formData.append('file', request.file);

  try {
    const response = await fetch(`${BACKEND_URL}/api/audio/predict`, {
      method: 'POST',
      body: formData,
      // Don't set Content-Type header - browser will set it with boundary for multipart/form-data
    });

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({ error: 'Request failed' }));
      throw new Error(errorData.detail || errorData.error || `Server error: ${response.status}`);
    }

    const data = await response.json();
    return data as AudioPredictionResponse;
  } catch (error) {
    if (error instanceof Error) {
      throw error;
    }
    throw new Error('Failed to connect to audio prediction server');
  }
};

// =============================================================================
// Audio watermarking API
// =============================================================================
export interface WatermarkExtractResponse {
  watermark: string;
}

function getFilenameFromContentDisposition(contentDisposition: string | null): string | null {
  // Example: attachment; filename="watermarked_audio.wav"
  if (!contentDisposition) return null;
  const match = /filename\*?=(?:UTF-8'')?["']?([^"';]+)["']?/i.exec(contentDisposition);
  return match?.[1] ?? null;
}

export const embedWatermark = async (
  request: { file: File; watermark: string }
): Promise<{ watermarkedFile: Blob; filename: string }> => {
  const formData = new FormData();
  formData.append('file', request.file);
  formData.append('watermark', request.watermark);

  try {
    const response = await fetch(`${BACKEND_URL}/api/watermark/embed`, {
      method: 'POST',
      body: formData,
      // Let browser set multipart boundary
    });

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({ detail: 'Request failed' }));
      throw new Error(errorData.detail || errorData.error || `Server error: ${response.status}`);
    }

    const blob = await response.blob();
    const filenameFromHeader = getFilenameFromContentDisposition(response.headers.get('content-disposition'));

    const originalName = request.file.name || 'audio.wav';
    const base = originalName.includes('.') ? originalName.slice(0, originalName.lastIndexOf('.')) : originalName;
    const filename = filenameFromHeader || `${base}_watermarked.wav`;

    return { watermarkedFile: blob, filename };
  } catch (error) {
    if (error instanceof Error) {
      throw error;
    }
    throw new Error('Failed to connect to watermark embed server');
  }
};

export const extractWatermark = async (
  request: { file: File }
): Promise<WatermarkExtractResponse> => {
  const formData = new FormData();
  formData.append('file', request.file);

  try {
    const response = await fetch(`${BACKEND_URL}/api/watermark/extract`, {
      method: 'POST',
      body: formData,
    });

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({ detail: 'Request failed' }));
      throw new Error(errorData.detail || errorData.error || `Server error: ${response.status}`);
    }

    const data = await response.json();
    return data as WatermarkExtractResponse;
  } catch (error) {
    if (error instanceof Error) {
      throw error;
    }
    throw new Error('Failed to connect to watermark extract server');
  }
};
