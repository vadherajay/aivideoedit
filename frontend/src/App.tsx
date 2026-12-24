import { useEffect, useRef, useState } from "react";
import {
  ArrowDownToLine,
  AudioLines,
  Check,
  Clapperboard,
  FileArchive,
  Film,
  FolderUp,
  LoaderCircle,
  LockKeyhole,
  Sparkles,
  Upload,
  X,
} from "lucide-react";

type JobStatus = "queued" | "processing" | "completed" | "failed" | "cancelled";
type AspectRatio = "9:16" | "16:9" | "1:1";

interface Scene {
  start: number;
  end: number;
  narration: string;
  image: number;
}

interface Metadata {
  duration: number;
  width: number;
  height: number;
  fps: number;
  aspect_ratio: AspectRatio;
  language: string;
  scene_count: number;
  word_count: number;
  scenes: Scene[];
}

interface RenderJob {
  id: string;
  status: JobStatus;
  progress: number;
  message: string;
  error?: string | null;
  metadata?: Metadata | null;
  video_url?: string | null;
  download_url?: string | null;
}

function formatSize(bytes: number): string {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function App() {
  const zipInput = useRef<HTMLInputElement>(null);
  const audioInput = useRef<HTMLInputElement>(null);
  const [imagesZip, setImagesZip] = useState<File | null>(null);
  const [audio, setAudio] = useState<File | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [job, setJob] = useState<RenderJob | null>(null);
  const [busy, setBusy] = useState(false);
  const [aspectRatio, setAspectRatio] = useState<AspectRatio>("9:16");
  const [error, setError] = useState("");

  useEffect(() => {
    if (!jobId) return;
    let active = true;
    let timer = 0;
    const poll = async () => {
      try {
        const response = await fetch(`/api/jobs/${jobId}`);
        const result = await response.json() as RenderJob & { detail?: string };
        if (!response.ok) throw new Error(result.detail || "Could not read render progress.");
        if (!active) return;
        setJob(result);
        if (result.status === "queued" || result.status === "processing") {
          timer = window.setTimeout(poll, 1200);
        }
      } catch (reason) {
        if (!active) return;
        setError(reason instanceof Error ? reason.message : "Could not read render progress.");
      }
    };
    void poll();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [jobId]);

  const chooseZip = (file?: File) => {
    if (!file || processing || busy) return;
    setError("");
    setJob(null);
    setJobId(null);
    if (!file.name.toLowerCase().endsWith(".zip") || file.size > 300 * 1024 * 1024) {
      setError(file.size > 300 * 1024 * 1024
        ? "The scene image ZIP must be 300 MB or smaller."
        : "Choose a ZIP archive of scene images.");
      return;
    }
    setImagesZip(file);
  };

  const chooseAudio = (file?: File) => {
    if (!file || processing || busy) return;
    setError("");
    setJob(null);
    setJobId(null);
    if (!/\.(mp3|wav|m4a)$/i.test(file.name) || file.size > 150 * 1024 * 1024) {
      setError(file.size > 150 * 1024 * 1024
        ? "The voiceover must be 150 MB or smaller."
        : "Choose an MP3, WAV, or M4A voiceover.");
      return;
    }
    setAudio(file);
  };

  const startRender = async () => {
    if (!imagesZip || !audio || busy) return;
    setBusy(true);
    setError("");
    setJob(null);
    setJobId(null);
    const form = new FormData();
    form.append("images_zip", imagesZip);
    form.append("audio", audio);
    form.append("aspect_ratio", aspectRatio);
    try {
      const response = await fetch("/api/jobs", { method: "POST", body: form });
      const result = await response.json() as { id?: string; detail?: string };
      if (!response.ok || !result.id) {
        throw new Error(result.detail || "Could not start the video render.");
      }
      setJobId(result.id);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not start the video render.");
    } finally {
      setBusy(false);
    }
  };

  const cancelRender = async () => {
    if (!jobId) return;
    try {
      const response = await fetch(`/api/jobs/${jobId}`, { method: "DELETE" });
      const result = await response.json() as RenderJob & { detail?: string };
      if (!response.ok) throw new Error(result.detail || "Could not cancel this render.");
      setJob(result);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not cancel this render.");
    }
  };

  const reset = () => {
    setJob(null);
    setJobId(null);
    setError("");
    setImagesZip(null);
    setAudio(null);
    if (zipInput.current) zipInput.current.value = "";
    if (audioInput.current) audioInput.current.value = "";
  };

  const processing = job?.status === "queued" || job?.status === "processing";

  return (
    <main className="app-shell">
      <header className="topbar">
        <a className="brand" href="/" aria-label="Stick Yield Studio home">
          <span className="brand-mark"><span /></span>
          <span className="brand-name">STICK<span>YIELD</span></span>
          <span className="brand-divider" />
          <span className="brand-product">STUDIO</span>
        </a>
        <div className="local-badge"><LockKeyhole size={13} /> PRIVATE & LOCAL</div>
      </header>

      <section className="hero">
        <div className="eyebrow"><span className="eyebrow-line" /> YOUR STORY, CINEMATICALLY TOLD</div>
        <h1>From voice to <span>vision.</span></h1>
        <p className="hero-copy">
          Drop in your images and voiceover. Your story finds its rhythm —
          perfectly cut, captioned, and ready to share.
        </p>
        <div className="workflow">
          <div className="workflow-item"><span className="step-number">01</span><span>ADD YOUR ASSETS</span></div>
          <span className="workflow-rule" />
          <div className="workflow-item"><span className="step-number">02</span><span>LET THE STUDIO EDIT</span></div>
          <span className="workflow-rule" />
          <div className="workflow-item"><span className="step-number">03</span><span>PREVIEW & EXPORT</span></div>
        </div>
      </section>

      <section className="workspace">
        <div className="upload-panel">
          <div className="panel-heading">
            <div>
              <span className="section-kicker">THE MATERIAL</span>
              <h2>Start with your story</h2>
            </div>
            <span className="required-note">2 FILES REQUIRED</span>
          </div>
          <div className="upload-grid">
            <div
              className={`upload-card ${imagesZip ? "has-file" : ""}`}
              onDragOver={(event) => event.preventDefault()}
              onDrop={(event) => {
                event.preventDefault();
                chooseZip(event.dataTransfer.files[0]);
              }}
            >
              <input
                ref={zipInput}
                className="visually-hidden"
                type="file"
                accept=".zip,application/zip"
                disabled={processing || busy}
                onChange={(event) => chooseZip(event.target.files?.[0])}
              />
              <div className="upload-card-top">
                <span className="upload-icon"><FileArchive size={19} /></span>
                <span className="file-format">ZIP ARCHIVE</span>
                {imagesZip && <button className="remove-file" disabled={processing || busy} onClick={() => setImagesZip(null)} aria-label="Remove image archive"><X size={15} /></button>}
              </div>
              <div className="upload-description">
                <h3>Scene images</h3>
                <p>One ZIP. Your images in any order.</p>
              </div>
              {imagesZip ? (
                <div className="selected-file">
                  <span className="file-check"><Check size={13} /></span>
                  <span className="file-name">{imagesZip.name}</span>
                  <span className="file-size">{formatSize(imagesZip.size)}</span>
                </div>
              ) : (
                <button className="choose-button" onClick={() => zipInput.current?.click()}>
                  <FolderUp size={15} /> Choose ZIP file
                </button>
              )}
            </div>
            <div
              className={`upload-card ${audio ? "has-file" : ""}`}
              onDragOver={(event) => event.preventDefault()}
              onDrop={(event) => {
                event.preventDefault();
                chooseAudio(event.dataTransfer.files[0]);
              }}
            >
              <input
                ref={audioInput}
                className="visually-hidden"
                type="file"
                accept=".mp3,.wav,.m4a,audio/mpeg,audio/wav,audio/mp4"
                disabled={processing || busy}
                onChange={(event) => chooseAudio(event.target.files?.[0])}
              />
              <div className="upload-card-top">
                <span className="upload-icon"><AudioLines size={19} /></span>
                <span className="file-format">MP3 · WAV · M4A</span>
                {audio && <button className="remove-file" disabled={processing || busy} onClick={() => setAudio(null)} aria-label="Remove voiceover"><X size={15} /></button>}
              </div>
              <div className="upload-description">
                <h3>Voiceover</h3>
                <p>Your narration, exactly as recorded.</p>
              </div>
              {audio ? (
                <div className="selected-file">
                  <span className="file-check"><Check size={13} /></span>
                  <span className="file-name">{audio.name}</span>
                  <span className="file-size">{formatSize(audio.size)}</span>
                </div>
              ) : (
                <button className="choose-button" onClick={() => audioInput.current?.click()}>
                  <Upload size={15} /> Choose audio file
                </button>
              )}
            </div>
          </div>

          <label className="format-select">
            <span>EXPORT FORMAT</span>
            <select
              value={aspectRatio}
              disabled={processing || busy}
              onChange={(event) => setAspectRatio(event.target.value as AspectRatio)}
            >
              <option value="9:16">Portrait · 9:16 (1080 × 1920)</option>
              <option value="16:9">Landscape · 16:9 (1920 × 1080)</option>
              <option value="1:1">Square · 1:1 (1080 × 1080)</option>
            </select>
          </label>

          <div className="privacy-note">
            <LockKeyhole size={14} />
            <span>Your files stay on this computer. AI models run locally — no paid APIs.</span>
          </div>

          {(!jobId || job?.status === "failed" || job?.status === "cancelled") && (
            <button
              className="render-button"
              onClick={() => void startRender()}
              disabled={!imagesZip || !audio || busy || processing}
            >
              {busy ? <LoaderCircle className="spin" size={17} /> : <Sparkles size={17} />}
              <span>{busy ? "Starting your render..." : "Create my video"}</span>
              {!busy && <span className="button-arrow">↗</span>}
            </button>
          )}

          {error && <div className="error-message" role="alert">{error}</div>}

          {job && (
            <div className="progress-card" aria-live="polite">
              <div className="progress-heading">
                <div className="progress-icon">
                  {job.status === "completed" ? <Check size={18} /> : job.status === "failed" ? <X size={18} /> : <LoaderCircle className="spin" size={18} />}
                </div>
                <div className="progress-label">
                  <strong>{job.status === "completed" ? "Render complete" : job.status === "failed" ? "Render stopped" : job.status === "cancelled" ? "Editing canceled" : "Making your video"}</strong>
                  <span>{job.message}</span>
                </div>
                <span className="progress-percent">{job.progress}%</span>
              </div>
              <div className="progress-track"><span style={{ width: `${job.progress}%` }} /></div>
              {job.status === "failed" && job.error && <div className="error-message">{job.error}</div>}
              {job.status === "cancelled" && <div className="cancelled-message">This render was canceled. Your uploaded files remain available locally.</div>}
              {processing && (
                <button className="cancel-button" onClick={() => void cancelRender()}>
                  Cancel editing
                </button>
              )}
            </div>
          )}
        </div>

        <aside className="output-panel">
          {job?.status === "completed" && job.metadata && job.video_url ? (
            <div className="output-ready">
              <div className="output-header">
                <div>
                  <span className="section-kicker">READY TO SHARE</span>
                  <h2>Your finished film</h2>
                </div>
                <span className="ready-indicator"><span /> READY</span>
              </div>
              <div className="video-frame" style={{ aspectRatio: job.metadata.aspect_ratio.replace(":", " / ") }}>
                <video src={job.video_url} controls playsInline />
                <div className="video-tag"><Film size={12} /> {job.metadata.aspect_ratio} VIDEO</div>
              </div>
              <div className="video-meta">
                <span>{job.metadata.width} × {job.metadata.height}</span>
                <i />
                <span>{job.metadata.fps} FPS</span>
                <i />
                <span>{Math.floor(job.metadata.duration / 60)}:{String(Math.round(job.metadata.duration % 60)).padStart(2, "0")}</span>
                <i />
                <span>{job.metadata.scene_count} scenes</span>
              </div>
              <a className="download-button" href={job.download_url || job.video_url} download>
                <ArrowDownToLine size={17} /> Download MP4
              </a>
              <button className="start-over" onClick={reset}>Create another video</button>
            </div>
          ) : (
            <div className={`preview-placeholder ${processing ? "is-processing" : ""}`}>
              <div className="placeholder-top">
                <span className="section-kicker">THE CANVAS</span>
                <span className="aspect-pill">{aspectRatio}</span>
              </div>
              <div className="phone-stage">
                <div className="phone-outline">
                  <div className="phone-screen">
                    <div className="screen-glow" />
                    <div className="screen-content">
                      {processing ? (
                        <>
                          <span className="processing-orbit"><Clapperboard size={25} /></span>
                          <span className="processing-word">CRAFTING</span>
                          <span className="processing-line">YOUR STORY, FRAME BY FRAME</span>
                        </>
                      ) : (
                        <>
                          <span className="placeholder-play"><Clapperboard size={26} /></span>
                          <span className="screen-title">Your video<br /><em>preview.</em></span>
                          <span className="screen-subtitle">Your finished film will appear here.</span>
                          <span className="screen-caption">
                            {aspectRatio === "9:16" ? "1080 × 1920" : aspectRatio === "16:9" ? "1920 × 1080" : "1080 × 1080"} · MP4
                          </span>
                        </>
                      )}
                    </div>
                    <div className="screen-progress"><span style={{ width: processing ? `${job?.progress || 5}%` : "27%" }} /></div>
                  </div>
                </div>
                <div className="stage-glow" />
              </div>
              <div className="preview-footer">
                <span>{processing ? "LOCAL AI IS AT WORK" : "A NEW CANVAS AWAITS"}</span>
                <span><Sparkles size={12} /> {processing ? "NO CLOUD REQUIRED" : "1080 × 1920 · MP4"}</span>
              </div>
            </div>
          )}
        </aside>
      </section>

      <footer className="page-footer">
        <span>STICK YIELD <span className="footer-dot">·</span> STORY STUDIO</span>
        <span>MADE FOR STORIES THAT STAY WITH YOU</span>
      </footer>
    </main>
  );
}

export default App;
