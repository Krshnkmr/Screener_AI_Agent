import os
import threading
import psutil
import matplotlib
matplotlib.use("Agg")  # Headless backend so no popup window blocks your script
import matplotlib.pyplot as plt
from opentelemetry import metrics, trace
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader, ConsoleMetricExporter
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.resources import Resource
from config import OUTPUT_DIR


class HardwareTelemetry:
    """Tracks System CPU/RAM and Ollama process CPU/RAM using OpenTelemetry and saves a PNG graph."""

    def __init__(self):
        os.makedirs(OUTPUT_DIR, exist_ok=True)
        self.log_path = os.path.join(OUTPUT_DIR, "otel_hardware_metrics.log")
        self._log_file = open(self.log_path, "a", encoding="utf-8")

        self.samples = []
        self._lock = threading.Lock()
        self._stop_event = threading.Event()

        # 1. Initialize OpenTelemetry Resource & Providers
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

        # 2. Register OpenTelemetry Observable Gauges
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
        while not self._stop_event.is_set():
            sys_cpu = psutil.cpu_percent(interval=1.0)
            sec += 1
            vm = psutil.virtual_memory()
            sys_ram_gb = round(vm.used / (1024 ** 3), 2)

            ollama_rss = 0
            ollama_cpu = 0.0
            for proc in psutil.process_iter(["name", "memory_info", "cpu_percent"]):
                try:
                    pname = (proc.info["name"] or "").lower()
                    if "ollama" in pname:
                        ollama_rss += proc.info["memory_info"].rss
                        ollama_cpu += (proc.info["cpu_percent"] or 0.0) / num_cores
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass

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
                self.samples.append(snap)

    def reset_window(self):
        with self._lock:
            self.samples.clear()

    def get_summary(self) -> dict:
        with self._lock:
            if not self.samples:
                return {"peak_sys_cpu": 0, "avg_sys_cpu": 0, "peak_sys_ram_gb": 0, "peak_ollama_mb": 0, "peak_ollama_cpu": 0}
            return {
                "peak_sys_cpu": max(s["sys_cpu"] for s in self.samples),
                "avg_sys_cpu": round(sum(s["sys_cpu"] for s in self.samples) / len(self.samples), 1),
                "peak_sys_ram_gb": max(s["sys_ram_gb"] for s in self.samples),
                "peak_ollama_mb": max(s["ollama_ram_mb"] for s in self.samples),
                "peak_ollama_cpu": max(s["ollama_cpu"] for s in self.samples),
            }

    def save_graph(self, company: str) -> str | None:
        """Draws a clean 2-panel PNG line chart of RAM and CPU usage over time."""
        with self._lock:
            data = list(self.samples)
        if len(data) < 2:
            return None

        times = [i * 1.0 for i in range(len(data))]
        sys_ram = [s["sys_ram_gb"] for s in data]
        ollama_ram = [s["ollama_ram_gb"] for s in data]
        sys_cpu = [s["sys_cpu"] for s in data]
        ollama_cpu = [s["ollama_cpu"] for s in data]

        fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 6), sharex=True)
        fig.suptitle(f"OpenTelemetry Hardware Usage — {company}", fontsize=13, fontweight="bold")

        # Panel 1: Memory (RAM)
        ax1.plot(times, sys_ram, label="Total Laptop RAM Used (GB)", color="#1f77b4", linewidth=2)
        ax1.plot(times, ollama_ram, label="Ollama Model RAM (GB)", color="#ff7f0e", linewidth=2)
        ax1.axhline(13.8, color="red", linestyle="--", linewidth=1, label="Usable RAM Limit (13.8 GB)")
        ax1.set_ylabel("Memory (GB)")
        ax1.set_ylim(0, 14.5)
        ax1.grid(True, alpha=0.3)
        ax1.legend(loc="upper left", fontsize=8)

        # Panel 2: CPU %
        ax2.plot(times, sys_cpu, label="Total Ryzen 7 CPU (%)", color="#2ca02c", linewidth=2)
        ax2.plot(times, ollama_cpu, label="Ollama CPU (%)", color="#d62728", linewidth=2)
        ax2.set_ylabel("CPU Usage (%)")
        ax2.set_xlabel("Time (seconds)")
        ax2.set_ylim(0, 105)
        ax2.grid(True, alpha=0.3)
        ax2.legend(loc="upper left", fontsize=8)

        plt.tight_layout()
        graph_path = os.path.join(OUTPUT_DIR, f"{company.replace(' ', '_')}_hardware.png")
        plt.savefig(graph_path, dpi=150)
        plt.close(fig)
        return graph_path

    def stop(self):
        self._stop_event.set()
        self._thread.join(timeout=2)
        self.meter_provider.shutdown()
        self._log_file.close()
