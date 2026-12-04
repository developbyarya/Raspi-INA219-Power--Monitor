import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import serial
import serial.tools.list_ports
import threading
import time
import csv
from datetime import datetime
from collections import deque

import matplotlib.pyplot as plt
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg


class INA219MonitorApp:
    def __init__(self, root):
        self.root = root
        self.root.title("INA219 Power Monitor & Data Logger")
        self.root.geometry("950x720")

        # Variabel Serial & Threading
        self.ser = None
        self.is_connected = False
        self.read_thread = None
        self.data_lock = threading.Lock()
        self.start_time = 0.0

        # Buffer grafik (menyimpan 100 titik data terakhir agar performa tetap ringan)
        self.max_points = 100
        self.time_data = deque(maxlen=self.max_points)
        self.volt_data = deque(maxlen=self.max_points)
        self.curr_data = deque(maxlen=self.max_points)
        self.pow_data = deque(maxlen=self.max_points)
        self.latest_values = (0.0, 0.0, 0.0)

        # Variabel Perekaman Data (CSV)
        self.is_recording = False
        self.recorded_data = []

        self._build_ui()
        self._refresh_ports()
        self.root.protocol("WM_DELETE_WINDOW", self._on_closing)

        # Mulai loop pembaruan grafik GUI
        self._update_gui()

    def _build_ui(self):
        # --- Frame Kontrol Atas ---
        top_frame = ttk.Frame(self.root, padding=10)
        top_frame.pack(fill=tk.X)

        ttk.Label(top_frame, text="Port Serial:").pack(side=tk.LEFT, padx=(0, 5))
        self.port_var = tk.StringVar()
        self.port_combo = ttk.Combobox(top_frame, textvariable=self.port_var, width=22, state="readonly")
        self.port_combo.pack(side=tk.LEFT, padx=5)

        self.refresh_btn = ttk.Button(top_frame, text="Refresh", command=self._refresh_ports)
        self.refresh_btn.pack(side=tk.LEFT, padx=5)

        ttk.Label(top_frame, text="Baudrate:").pack(side=tk.LEFT, padx=(10, 5))
        self.baud_var = tk.StringVar(value="115200")
        self.baud_combo = ttk.Combobox(
            top_frame, textvariable=self.baud_var, values=["9600", "57600", "115200"], width=10, state="readonly"
        )
        self.baud_combo.pack(side=tk.LEFT, padx=5)

        self.connect_btn = ttk.Button(top_frame, text="Connect", command=self._toggle_connection)
        self.connect_btn.pack(side=tk.LEFT, padx=10)

        # Tombol Record
        self.record_btn = tk.Button(
            top_frame,
            text="Mulai Record",
            bg="#2e7d32",
            fg="white",
            font=("Arial", 10, "bold"),
            padx=12,
            pady=3,
            command=self._toggle_record,
        )
        self.record_btn.pack(side=tk.RIGHT, padx=5)

        # --- Frame Pembacaan Nilai Real-Time ---
        val_frame = ttk.LabelFrame(self.root, text="Pembacaan Real-Time", padding=10)
        val_frame.pack(fill=tk.X, padx=10, pady=(0, 5))

        self.volt_label = ttk.Label(val_frame, text="Tegangan: 0.000 V", font=("Arial", 12, "bold"), foreground="#1f77b4")
        self.volt_label.pack(side=tk.LEFT, expand=True)

        self.curr_label = ttk.Label(val_frame, text="Arus: 0.0000 A", font=("Arial", 12, "bold"), foreground="#ff7f0e")
        self.curr_label.pack(side=tk.LEFT, expand=True)

        self.pow_label = ttk.Label(val_frame, text="Daya: 0.0000 W", font=("Arial", 12, "bold"), foreground="#2ca02c")
        self.pow_label.pack(side=tk.LEFT, expand=True)

        self.rec_status_label = ttk.Label(val_frame, text="Status: Standby", font=("Arial", 10))
        self.rec_status_label.pack(side=tk.RIGHT, padx=10)

        # --- Frame Grafik Matplotlib ---
        plot_frame = ttk.Frame(self.root, padding=(10, 0, 10, 10))
        plot_frame.pack(fill=tk.BOTH, expand=True)

        self.fig = Figure(figsize=(8, 6), dpi=100)
        self.ax_volt = self.fig.add_subplot(311)
        self.ax_curr = self.fig.add_subplot(312, sharex=self.ax_volt)
        self.ax_pow = self.fig.add_subplot(313, sharex=self.ax_volt)

        (self.line_volt,) = self.ax_volt.plot([], [], color="#1f77b4", linewidth=1.8)
        (self.line_curr,) = self.ax_curr.plot([], [], color="#ff7f0e", linewidth=1.8)
        (self.line_pow,) = self.ax_pow.plot([], [], color="#2ca02c", linewidth=1.8)

        self.ax_volt.set_ylabel("Tegangan (V)")
        self.ax_volt.grid(True, linestyle="--", alpha=0.5)

        self.ax_curr.set_ylabel("Arus (A)")
        self.ax_curr.grid(True, linestyle="--", alpha=0.5)

        self.ax_pow.set_ylabel("Daya (W)")
        self.ax_pow.set_xlabel("Waktu (detik)")
        self.ax_pow.grid(True, linestyle="--", alpha=0.5)

        self.fig.tight_layout()

        self.canvas = FigureCanvasTkAgg(self.fig, master=plot_frame)
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)

    def _refresh_ports(self):
        ports = serial.tools.list_ports.comports()
        port_list = [port.device for port in ports]
        self.port_combo["values"] = port_list
        if port_list:
            self.port_combo.current(0)
        else:
            self.port_var.set("")

    def _toggle_connection(self):
        if not self.is_connected:
            port = self.port_var.get()
            if not port:
                messagebox.showwarning("Peringatan", "Pilih port serial terlebih dahulu!")
                return
            try:
                baud = int(self.baud_var.get())
                self.ser = serial.Serial(port, baud, timeout=1)
                time.sleep(1.5)  # Tunggu reset otomatis Arduino saat serial terbuka
                self.ser.reset_input_buffer()

                with self.data_lock:
                    self.time_data.clear()
                    self.volt_data.clear()
                    self.curr_data.clear()
                    self.pow_data.clear()

                self.start_time = time.time()
                self.is_connected = True
                self.connect_btn.config(text="Disconnect")
                self.port_combo.config(state="disabled")
                self.refresh_btn.config(state="disabled")

                self.read_thread = threading.Thread(target=self._read_serial_loop, daemon=True)
                self.read_thread.start()
            except Exception as e:
                messagebox.showerror("Koneksi Gagal", f"Tidak dapat membuka port {port}:\n{e}")
        else:
            self._disconnect()

    def _disconnect(self):
        self.is_connected = False
        if self.ser and self.ser.is_open:
            try:
                self.ser.close()
            except Exception:
                pass
        self.connect_btn.config(text="Connect")
        self.port_combo.config(state="readonly")
        self.refresh_btn.config(state="normal")

    def _read_serial_loop(self):
        while self.is_connected:
            try:
                if self.ser and self.ser.in_waiting > 0:
                    raw_line = self.ser.readline().decode("utf-8", errors="ignore").strip()
                    if not raw_line:
                        continue

                    parts = raw_line.split(",")
                    if len(parts) == 3:
                        try:
                            volt = float(parts[0])
                            curr = float(parts[1])
                            power = float(parts[2])
                            elapsed = time.time() - self.start_time

                            with self.data_lock:
                                self.time_data.append(elapsed)
                                self.volt_data.append(volt)
                                self.curr_data.append(curr)
                                self.pow_data.append(power)
                                self.latest_values = (volt, curr, power)

                                if self.is_recording:
                                    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
                                    self.recorded_data.append([timestamp, volt, curr, power])
                        except ValueError:
                            # Abaikan baris awal yang terpotong saat inisialisasi
                            continue
                else:
                    time.sleep(0.01)
            except serial.SerialException:
                self.root.after(0, self._handle_unexpected_disconnect)
                break

    def _handle_unexpected_disconnect(self):
        self._disconnect()
        messagebox.showerror("Koneksi Terputus", "Perangkat serial terputus secara tiba-tiba.")

    def _toggle_record(self):
        if not self.is_recording:
            if not self.is_connected:
                messagebox.showwarning("Peringatan", "Hubungkan perangkat serial terlebih dahulu sebelum merekam.")
                return

            with self.data_lock:
                self.recorded_data.clear()
                self.is_recording = True

            self.record_btn.config(text="Stop & Simpan CSV", bg="#c62828")
        else:
            with self.data_lock:
                self.is_recording = False
                data_to_save = list(self.recorded_data)

            self.record_btn.config(text="Mulai Record", bg="#2e7d32")
            self.rec_status_label.config(text="Status: Standby", foreground="black")
            self._save_to_csv(data_to_save)

    def _save_to_csv(self, data):
        if not data:
            messagebox.showinfo("Info", "Tidak ada data yang terekam untuk disimpan.")
            return

        default_name = f"ina219_log_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        file_path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV Files", "*.csv"), ("All Files", "*.*")],
            initialfile=default_name,
            title="Simpan Hasil Rekaman INA219",
        )

        if file_path:
            try:
                with open(file_path, mode="w", newline="", encoding="utf-8") as file:
                    writer = csv.writer(file)
                    writer.writerow(["Timestamp", "Tegangan (V)", "Arus (A)", "Daya (W)"])
                    writer.writerows(data)
                messagebox.showinfo("Berhasil", f"Sebanyak {len(data)} baris data berhasil disimpan ke:\n{file_path}")
            except Exception as e:
                messagebox.showerror("Gagal Menyimpan", f"Terjadi kesalahan saat menyimpan file:\n{e}")

    def _update_gui(self):
        with self.data_lock:
            t = list(self.time_data)
            v = list(self.volt_data)
            i = list(self.curr_data)
            p = list(self.pow_data)
            latest_v, latest_i, latest_p = self.latest_values
            rec_active = self.is_recording
            rec_count = len(self.recorded_data)

        # Update teks nilai terbaru
        self.volt_label.config(text=f"Tegangan: {latest_v:.3f} V")
        self.curr_label.config(text=f"Arus: {latest_i:.4f} A")
        self.pow_label.config(text=f"Daya: {latest_p:.4f} W")

        if rec_active:
            self.rec_status_label.config(text=f"Merekam: {rec_count} sampel", foreground="#c62828")

        # Update data grafik tanpa menggambar ulang seluruh figure
        if t:
            self.line_volt.set_data(t, v)
            self.line_curr.set_data(t, i)
            self.line_pow.set_data(t, p)

            for ax in (self.ax_volt, self.ax_curr, self.ax_pow):
                ax.relim()
                ax.autoscale_view()

            self.canvas.draw_idle()

        # Jadwalkan pembaruan berikutnya setiap 100 ms
        self.root.after(100, self._update_gui)

    def _on_closing(self):
        self.is_connected = False
        if self.ser and self.ser.is_open:
            self.ser.close()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = INA219MonitorApp(root)
    root.mainloop()