import os
import threading
import psutil
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from opentelemetry import metrics, trace
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader, ConsoleMetricExporter
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.resources import Resource
from config import OUTPUT_DIR


class HardwareTelemetry:
    """Tracks System & Ollama CPU/RAM from the very start of main.py until full completion."""

    def __init__(self):
        os.makedirs(OUTPUT_DIR, exist_ok=True)
        self.log_path = os.path.join(OUTPUT_DIR, "otel_hardware_metrics.log")
        self._log_file = open(self.log_path, "a", encoding="utf-8")

        self.all_samples = []      # Never cleared: stores the entire run from 0s to completion
        self.company_samples = []  # Window for current company stats
        self.stage_markers = []    # Marks timestamps when each company starts
        self._lock = threading.Lock()
        self._stop_event = threading.Event()

        resource = Resource.create({"service.name": "screener-ai-agent"})
        tracer_provider = TracerProvider(resource=resource)
        trace.set_tracer_provider(tracer_provider)
        self.tracer = trace.get_tracer("screener.pipeline")

        exporter = ConsoleMetricExporter(out=self._log_file)
        reader = PeriodicExportingMetricReader(exporter, export_interval_millis=2000)
        meter_provider = MeterProvider(resource=resource, metric_readers=[reader])
        metrics.set_meter_provider(meter_provider)
        self.meter_provider = meter_provider
        self.meter = metrics.get_meter("screener.hardware")

        self.meter.create_observable_gauge(
            "system.cpu.percent",
            callbacks=[lambda options: [metrics.Observation(self._latest.get("sys_cpu", 0.0))]],
            description="Total system CPU utilization %",
        )
        self.meter.create_observable_gauge(
            "system.memory.used_gb",
            callbacks=[lambda options: [metrics.Observation(self._latest.get("sys_ram_gb", 0.0))]],
            description="Total system RAM used in GB",
        )
        self.meter.create_observable_gauge(
            "ollama.memory.mb",
            callbacks=[lambda options: [metrics.Observation(self._latest.get("ollama_ram_mb", 0.0))]],
            description="Ollama process RAM accumulation in MB",
        )
        self.meter.create_observable_gauge(
            "ollama.cpu.percent",
            callbacks=[lambda options: [metrics.Observation(self._latest.get("ollama_cpu", 0.0))]],
            description="Ollama process CPU usage %",
        )

        self._latest = {"sys_cpu": 0.0, "sys_ram_gb": 0.0, "ollama_ram_mb": 0.0, "ollama_cpu": 0.0}
        self._thread = threading.Thread(target=self._poll_loop, daemon=True)

    def start(self):
        psutil.cpu_percent(interval=None)
        self._thread.start()

    def _poll_loop(self):
        num_cores = psutil.cpu_count(logical=True) or 1
        sec = 0
        tracked_procs = {}

        while not self._stop_event.is_set():
            sys_cpu = psutil.cpu_percent(interval=1.0)
            sec += 1
            vm = psutil.virtual_memory()
            sys_ram_gb = round(vm.used / (1024 ** 3), 2)

            ollama_rss = 0
            ollama_cpu = 0.0
            active_pids = set()

            for proc in psutil.process_iter(["pid", "name"]):
                try:
                    pid = proc.info["pid"]
                    pname = (proc.info["name"] or "").lower()
                    if "ollama" in pname or "llama" in pname:
                        active_pids.add(pid)
                        if pid not in tracked_procs:
                            p_obj = psutil.Process(pid)
                            p_obj.cpu_percent(interval=None)
                            tracked_procs[pid] = p_obj
                        else:
                            p_obj = tracked_procs[pid]
                            ollama_rss += p_obj.memory_info().rss
                            ollama_cpu += p_obj.cpu_percent(interval=None) / num_cores
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass

            for dead_pid in list(tracked_procs.keys()):
                if dead_pid not in active_pids:
                    del tracked_procs[dead_pid]

            snap = {
                "sec": sec,
                "sys_cpu": round(sys_cpu, 1),
                "sys_ram_gb": sys_ram_gb,
                "ollama_ram_gb": round(ollama_rss / (1024 ** 3), 2),
                "ollama_ram_mb": round(ollama_rss / (1024 ** 2), 1),
                "ollama_cpu": round(ollama_cpu, 1),
            }
            with self._lock:
                self._latest = snap
                self.all_samples.append(snap)
                self.company_samples.append(snap)

    def reset_window(self, label: str = ""):
        """Starts a fresh stats window for a company while preserving the full-run timeline."""
        with self._lock:
            self.company_samples.clear()
            if label:
                current_sec = len(self.all_samples)
                self.stage_markers.append((current_sec, label))

    def get_summary(self) -> dict:
        with self._lock:
            if not self.company_samples:
                return {"peak_sys_cpu": 0, "avg_sys_cpu": 0, "peak_sys_ram_gb": 0, "peak_ollama_mb": 0, "peak_ollama_cpu": 0}
            return {
                "peak_sys_cpu": max(s["sys_cpu"] for s in self.company_samples),
                "avg_sys_cpu": round(sum(s["sys_cpu"] for s in self.company_samples) / len(self.company_samples), 1),
                "peak_sys_ram_gb": max(s["sys_ram_gb"] for s in self.company_samples),
                "peak_ollama_mb": max(s["ollama_ram_mb"] for s in self.company_samples),
                "peak_ollama_cpu": max(s["ollama_cpu"] for s in self.company_samples),
            }

    def save_full_run_graph(self, title_tag: str = "FULL_RUN") -> str | None:
        """Plots the ENTIRE run from 0s (start) to completion with company start markers."""
        with self._lock:
            data = list(self.all_samples)
            markers = list(self.stage_markers)
        if len(data) < 2:
            return None

        # Use minutes on X-axis if total run exceeds 10 minutes (600s), else seconds
        use_minutes = len(data) > 600
        times = [(i / 60.0 if use_minutes else float(i)) for i in range(len(data))]
        x_label = "Elapsed Time (minutes)" if use_minutes else "Elapsed Time (seconds)"

        sys_ram = [s["sys_ram_gb"] for s in data]
        ollama_ram = [s["ollama_ram_gb"] for s in data]
        sys_cpu = [s["sys_cpu"] for s in data]
        ollama_cpu = [s["ollama_cpu"] for s in data]

        fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(12, 6.5), sharex=True)
        fig.suptitle(f"OpenTelemetry Full Execution Hardware Usage — {title_tag}", fontsize=13, fontweight="bold")

        # Panel 1: Memory (RAM)
        ax1.plot(times, sys_ram, label="Total Laptop RAM Used (GB)", color="#1f77b4", linewidth=2)
        ax1.plot(times, ollama_ram, label="Ollama Model RAM (GB)", color="#ff7f0e", linewidth=2)
        ax1.axhline(13.8, color="red", linestyle="--", linewidth=1, label="Usable RAM Limit (13.8 GB)")
        ax1.set_ylabel("Memory (GB)")
        ax1.set_ylim(0, 14.5)
        ax1.grid(True, alpha=0.3)

        # Panel 2: CPU %
        ax2.plot(times, sys_cpu, label="Total Ryzen 7 CPU (%)", color="#2ca02c", linewidth=2)
        ax2.plot(times, ollama_cpu, label="Ollama CPU (%)", color="#d62728", linewidth=2)
        ax2.set_ylabel("CPU Usage (%)")
        ax2.set_xlabel(x_label)
        ax2.set_ylim(0, 105)
        ax2.grid(True, alpha=0.3)

        # Add vertical markers showing when each company started
        for sec_mark, label in markers:
            x_pos = (sec_mark / 60.0) if use_minutes else float(sec_mark)
            ax1.axvline(x_pos, color="gray", linestyle=":", alpha=0.7)
            ax2.axvline(x_pos, color="gray", linestyle=":", alpha=0.7)
            ax1.text(x_pos, 13.9, f" {label}", fontsize=8, color="#333333", va="bottom")

        ax1.legend(loc="upper left", fontsize=8)
        ax2.legend(loc="upper left", fontsize=8)

        plt.tight_layout()
        graph_path = os.path.join(OUTPUT_DIR, f"{title_tag.replace(' ', '_')}_hardware.png")
        plt.savefig(graph_path, dpi=150)
        plt.close(fig)
        return graph_path

    def stop(self):
        self._stop_event.set()
        self._thread.join(timeout=2)
        self.meter_provider.shutdown()
        self._log_file.close()
 