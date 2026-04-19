import { useEffect, useMemo, useRef, useState } from 'react';
import { Music, Upload, ShieldCheck, ShieldAlert, Loader2, Download } from 'lucide-react';
import { Button } from '@/components/Button';
import { UploadDropzone } from '@/components/UploadDropzone';
import { MediaPreviewAudio } from '@/components/MediaPreviewAudio';
import { Toast, ToastType } from '@/components/Toast';
import { Card, CardHeader, CardTitle, CardContent } from '@/components/Card';
import { validateAudioFile, MAX_AUDIO_SIZE } from '@/lib/validators';
import { storage } from '@/lib/storage';

export default function AudioWatermark() {
  const [file, setFile] = useState<File | null>(null);
  const [watermarkedFile, setWatermarkedFile] = useState<File | null>(null);
  const [watermarkText, setWatermarkText] = useState('');

  // Must match backend constants in `backend/watermark/common.py`.
  const WATERMARK_REPETITION = 8;
  const WATERMARK_HEADER_BYTES = 9; // MAGIC(4) + version(1) + payload_len(2) + crc16(2)
  const MAX_WATERMARK_BYTES = 1024; // conservative cap in backend

  const [watermarkCapacityBytes, setWatermarkCapacityBytes] = useState<number | null>(null);
  const [isComputingCapacity, setIsComputingCapacity] = useState(false);
  const capacityRunIdRef = useRef(0);

  const [embeddedPreviewUrl, setEmbeddedPreviewUrl] = useState<string | null>(null);
  const downloadUrl = useMemo(() => {
    if (!watermarkedFile) return null;
    // This URL is only used for download; we revoke it via useEffect below.
    return URL.createObjectURL(watermarkedFile);
  }, [watermarkedFile]);

  useEffect(() => {
    if (!downloadUrl) return;
    return () => URL.revokeObjectURL(downloadUrl);
  }, [downloadUrl]);

  const [extractedText, setExtractedText] = useState<string | null>(null);
  const [isEmbedding, setIsEmbedding] = useState(false);
  const [isExtracting, setIsExtracting] = useState(false);
  const [toast, setToast] = useState<{ type: ToastType; message: string } | null>(null);

  const watermarkBytes = useMemo(() => {
    if (!watermarkText) return 0;
    return new TextEncoder().encode(watermarkText).length;
  }, [watermarkText]);

  useEffect(() => {
    // Keep preview URL in sync with the actual watermarked file.
    if (!watermarkedFile) {
      setEmbeddedPreviewUrl(null);
      return;
    }
    const url = URL.createObjectURL(watermarkedFile);
    setEmbeddedPreviewUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [watermarkedFile]);

  const handleFileSelect = async (selectedFile: File) => {
    const validation = validateAudioFile(selectedFile);
    if (!validation.valid) {
      setToast({ type: 'error', message: validation.error! });
      return;
    }

    setFile(selectedFile);
    setWatermarkedFile(null);
    setExtractedText(null);
    setWatermarkCapacityBytes(null);
    setToast({ type: 'success', message: 'Audio loaded successfully' });

    storage.addRecentUpload({
      filename: selectedFile.name,
      type: 'audio',
      size: selectedFile.size,
    });

    // Estimate watermark capacity (so we can warn early if the text is too long).
    // This runs on the client only; watermarking APIs remain unchanged.
    const runId = capacityRunIdRef.current + 1;
    capacityRunIdRef.current = runId;
    setIsComputingCapacity(true);
    try {
      const arrayBuffer = await selectedFile.arrayBuffer();
      const AudioContextCtor =
        window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      const ctx = new AudioContextCtor();

      const audioBuffer: AudioBuffer = await (ctx.decodeAudioData as any)(arrayBuffer.slice(0));
      // Close the context to release audio threads/resources.
      await ctx.close();

      const flatLen = audioBuffer.length * audioBuffer.numberOfChannels;
      const maxBitsTotal = Math.floor(flatLen / WATERMARK_REPETITION);
      const headerBits = WATERMARK_HEADER_BYTES * 8;

      const maxPayloadBits = Math.max(0, maxBitsTotal - headerBits);
      const maxPayloadBytesByAudio = Math.floor(maxPayloadBits / 8);
      const capacityBytes = Math.min(MAX_WATERMARK_BYTES, maxPayloadBytesByAudio);

      if (capacityRunIdRef.current === runId) {
        setWatermarkCapacityBytes(capacityBytes);
      }
    } catch {
      if (capacityRunIdRef.current === runId) {
        setWatermarkCapacityBytes(null);
      }
    } finally {
      if (capacityRunIdRef.current === runId) {
        setIsComputingCapacity(false);
      }
    }
  };

  const handleEmbed = async () => {
    if (!file) {
      setToast({ type: 'warning', message: 'Please upload an audio file first' });
      return;
    }
    if (!watermarkText.trim()) {
      setToast({ type: 'warning', message: 'Please enter watermark text' });
      return;
    }

    if (watermarkCapacityBytes !== null && watermarkCapacityBytes <= 0) {
      setToast({ type: 'error', message: 'This audio is too short to embed a watermark.' });
      return;
    }
    if (watermarkCapacityBytes !== null && watermarkBytes > watermarkCapacityBytes) {
      setToast({
        type: 'error',
        message: `Watermark too long for this audio. Max: ${watermarkCapacityBytes} bytes. You: ${watermarkBytes} bytes.`,
      });
      return;
    }

    setIsEmbedding(true);
    setExtractedText(null);
    setWatermarkedFile(null);

    try {
      const { embedWatermark, extractWatermark } = await import('@/lib/api');

      const response = await embedWatermark({ file, watermark: watermarkText });
      const newWatermarkedFile = new File([response.watermarkedFile], response.filename, {
        type: 'audio/wav',
      });

      setWatermarkedFile(newWatermarkedFile);
      setIsEmbedding(false);
      setToast({ type: 'success', message: 'Watermark embedded successfully' });

      // Auto-extract after embedding for a better UX check.
      try {
        const extracted = await extractWatermark({ file: newWatermarkedFile });
        setExtractedText(extracted.watermark);
      } catch {
        // Extraction is optional; embedding itself succeeded.
      }
    } catch (error) {
      setIsEmbedding(false);
      const errorMessage = error instanceof Error ? error.message : 'Embedding failed';
      setToast({ type: 'error', message: errorMessage });
    }
  };

  const handleExtract = async () => {
    const target = watermarkedFile ?? file;
    if (!target) {
      setToast({ type: 'warning', message: 'Please upload an audio file first' });
      return;
    }

    setIsExtracting(true);
    setExtractedText(null);
    try {
      const { extractWatermark } = await import('@/lib/api');
      const extracted = await extractWatermark({ file: target });
      setExtractedText(extracted.watermark);
      setToast({ type: 'success', message: 'Watermark extracted' });
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : 'Extraction failed';
      setToast({ type: 'error', message: errorMessage });
    } finally {
      setIsExtracting(false);
    }
  };

  const watermarkMatches = useMemo(() => {
    if (!extractedText) return null;
    return extractedText.trim() === watermarkText.trim();
  }, [extractedText, watermarkText]);

  return (
    <div className="min-h-screen py-12 bg-gradient-to-b from-background to-muted/30">
      <div className="container mx-auto px-4">
        {/* Header */}
        <div className="text-center mb-12">
          <div className="inline-flex items-center gap-2 px-4 py-2 rounded-full glass-card mb-4">
            <ShieldCheck className="w-4 h-4 text-primary" />
            <span className="text-sm font-medium">Audio Watermarking</span>
          </div>
          <h1 className="text-4xl md:text-5xl font-bold mb-4">Embed & Extract Watermarks</h1>
          <p className="text-lg text-muted-foreground max-w-2xl mx-auto">
            Embed a text watermark into audio with minimal distortion, then extract it later.
          </p>
        </div>

        {/* Main Content */}
        <div className="grid lg:grid-cols-2 gap-8 max-w-7xl mx-auto">
          {/* Left Column */}
          <div className="space-y-6">
            <UploadDropzone
              onFileSelect={handleFileSelect}
              accept="audio/wav,audio/mpeg,audio/mp3,audio/mp4,audio/flac,audio/x-flac,.wav,.mp3,.m4a,.flac"
              maxSize={MAX_AUDIO_SIZE}
              disabled={isEmbedding || isExtracting}
            />

            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <Upload className="w-5 h-5 text-primary" />
                  Watermark Settings
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-4">
                <div>
                  <label className="block text-sm font-medium mb-2">Watermark Text</label>
                  <textarea
                    value={watermarkText}
                    onChange={(e) => setWatermarkText(e.target.value)}
                    rows={4}
                    className="w-full px-4 py-3 rounded-lg bg-background border border-input focus:ring-2 focus:ring-ring focus:border-ring"
                    placeholder="e.g., DeepShield Watermark - Client ID 42"
                    disabled={isEmbedding || isExtracting}
                  />
                  <p className="text-xs text-muted-foreground mt-2">Tip: keep it short (up to ~1KB UTF-8).</p>

                  {watermarkCapacityBytes !== null && (
                    <p className="text-xs text-muted-foreground mt-2">
                      Max for this audio: {watermarkCapacityBytes} bytes {watermarkBytes ? `(you: ${watermarkBytes} bytes)` : ''}
                    </p>
                  )}

                  {watermarkCapacityBytes !== null && watermarkCapacityBytes > 0 && watermarkBytes > watermarkCapacityBytes && (
                    <p className="text-xs text-red-500 mt-2">
                      Too long. Reduce text to &lt;= {watermarkCapacityBytes} bytes.
                    </p>
                  )}

                  {isComputingCapacity && (
                    <p className="text-xs text-muted-foreground mt-2">Calculating watermark capacity...</p>
                  )}
                </div>

                <div className="flex gap-4">
                  <Button
                    onClick={handleEmbed}
                    loading={isEmbedding}
                    disabled={
                      !file ||
                      !watermarkText.trim() ||
                      isEmbedding ||
                      (watermarkCapacityBytes !== null && watermarkBytes > watermarkCapacityBytes)
                    }
                    className="flex-1"
                    variant="secondary"
                    size="lg"
                  >
                    {isEmbedding ? 'Embedding...' : 'Embed Watermark'}
                  </Button>
                  <Button
                    onClick={handleExtract}
                    loading={isExtracting}
                    disabled={!file || isEmbedding || isExtracting}
                    variant="outline"
                    size="lg"
                  >
                    {isExtracting ? 'Extracting...' : 'Extract'}
                  </Button>
                </div>
              </CardContent>
            </Card>

            {watermarkedFile && downloadUrl && (
              <Card>
                <CardHeader>
                  <CardTitle className="flex items-center gap-2">
                    <Download className="w-5 h-5 text-primary" />
                    Download Watermarked Audio
                  </CardTitle>
                </CardHeader>
                <CardContent>
                  <a
                    href={downloadUrl}
                    download={watermarkedFile.name}
                    className="inline-flex items-center justify-center w-full px-6 py-3 rounded-xl bg-primary text-primary-foreground hover:opacity-90 transition-opacity"
                  >
                    Download {watermarkedFile.name}
                  </a>
                </CardContent>
              </Card>
            )}
          </div>

          {/* Right Column */}
          <div className="space-y-6">
            <div className="space-y-6">
              {file && <MediaPreviewAudio file={file} />}
              {watermarkedFile && embeddedPreviewUrl && (
                // MediaPreviewAudio expects a File, but it only uses it to create an Object URL.
                // Showing preview from the File keeps the player + spectrogram consistent.
                <MediaPreviewAudio file={watermarkedFile} />
              )}
            </div>

            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  {extractedText ? (
                    watermarkMatches ? (
                      <ShieldCheck className="w-5 h-5 text-green-500" />
                    ) : (
                      <ShieldAlert className="w-5 h-5 text-red-500" />
                    )
                  ) : (
                    <Music className="w-5 h-5" />
                  )}
                  Watermark Result
                </CardTitle>
              </CardHeader>
              <CardContent>
                {isExtracting ? (
                  <div className="flex flex-col items-center justify-center py-8 gap-4">
                    <Loader2 className="w-12 h-12 animate-spin text-secondary" />
                    <p className="text-muted-foreground">Extracting watermark...</p>
                  </div>
                ) : extractedText ? (
                  <div className="space-y-4">
                    <div
                      className={`p-4 rounded-xl border ${
                        watermarkMatches
                          ? 'bg-green-500/10 border-green-500/30'
                          : 'bg-red-500/10 border-red-500/30'
                      }`}
                    >
                      <div className="text-sm text-muted-foreground mb-2">
                        {watermarkMatches === null
                          ? 'Extracted watermark'
                          : watermarkMatches
                          ? 'Match confirmed'
                          : 'Extracted value differs'}
                      </div>
                      <div className="text-sm font-medium break-words whitespace-pre-wrap">
                        {extractedText}
                      </div>
                    </div>
                  </div>
                ) : (
                  <div className="text-center py-8 text-muted-foreground">
                    <Music className="w-12 h-12 mx-auto mb-4 opacity-50" />
                    <p>Embed and/or extract a watermark to see it here.</p>
                  </div>
                )}
              </CardContent>
            </Card>
          </div>
        </div>
      </div>

      {/* Toast Notifications */}
      {toast && (
        <Toast type={toast.type} message={toast.message} onClose={() => setToast(null)} />
      )}
    </div>
  );
}

