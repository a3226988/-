import subprocess
import re
import os
import sys
import math
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
import threading
import winreg

# Windows隐藏窗口标志
if sys.platform == 'win32':
    CREATE_NO_WINDOW = subprocess.CREATE_NO_WINDOW
else:
    CREATE_NO_WINDOW = 0

# Windows系统核心进程和服务进程（真正的系统进程）
SYSTEM_PROCESSES = {
    # Windows核心系统进程
    'system', 'system idle process', 'smss.exe', 'csrss.exe', 'wininit.exe',
    'services.exe', 'lsass.exe', 'svchost.exe', 'winlogon.exe',
    'taskhostw.exe', 'dwm.exe', 'audiodg.exe', 'spoolsv.exe', 'lsaiso.exe',
    'fontdrvhost.exe', 'conhost.exe',
    # Windows系统服务
    'RuntimeBroker.exe', 'StartMenuExperienceHost.exe',
    'ShellExperienceHost.exe', 'SearchUI.exe', 'SearchIndexer.exe',
    'WUDFHost.exe', 'MsMpEng.exe', 'mDNSResponder.exe',
}

def get_port_info():
    try:
        result = subprocess.run(
            ['netstat', '-ano'],
            capture_output=True,
            text=True,
            encoding='gbk',
            creationflags=CREATE_NO_WINDOW
        )
        output = result.stdout
        lines = output.split('\n')
        ports = []
        
        for line in lines:
            line = line.strip()
            if not line or ('TCP' not in line and 'UDP' not in line):
                continue
            
            parts = re.split(r'\s+', line)
            if len(parts) < 4:
                continue
            
            protocol = parts[0]
            local_addr = parts[1]
            foreign_addr = parts[2]
            
            # TCP has state, UDP doesn't
            if protocol == 'TCP' and len(parts) >= 5:
                state = parts[3]
                pid = parts[-1]
            elif protocol == 'UDP' and len(parts) >= 4:
                state = ''
                pid = parts[-1]
            else:
                continue
            
            if ':' in local_addr:
                # Handle IPv6 addresses like [::]:port or [::1]:port
                if local_addr.startswith('['):
                    # Format: [IPv6]:port
                    match = re.match(r'\[([^\]]+)\]:(.+)', local_addr)
                    if match:
                        addr, port = match.groups()
                        if port.isdigit():
                            ports.append({
                                'protocol': protocol,
                                'port': int(port),
                                'local_addr': local_addr,
                                'foreign_addr': foreign_addr,
                                'state': state,
                                'pid': int(pid) if pid.isdigit() else 0
                            })
                else:
                    # Format: IPv4:port
                    _, port = local_addr.rsplit(':', 1)
                    if port.isdigit():
                        ports.append({
                            'protocol': protocol,
                            'port': int(port),
                            'local_addr': local_addr,
                            'foreign_addr': foreign_addr,
                            'state': state,
                            'pid': int(pid) if pid.isdigit() else 0
                        })
        
        return ports
    except Exception as e:
        print(f"获取端口信息失败: {e}")
        return []

def get_process_name(pid):
    try:
        result = subprocess.run(
            ['tasklist', '/FI', f'PID eq {pid}', '/FO', 'CSV'],
            capture_output=True,
            text=True,
            encoding='gbk',
            creationflags=CREATE_NO_WINDOW
        )
        output = result.stdout
        lines = output.strip().split('\n')
        if len(lines) >= 2:
            parts = lines[1].split(',')
            if len(parts) > 0:
                name = parts[0].strip('"')
                return name
        return f'未知进程({pid})'
    except Exception as e:
        print(f"获取进程名称失败: {e}")
        return f'未知进程({pid})'

def is_system_process(process_name):
    return process_name.lower() in SYSTEM_PROCESSES

def kill_process(pid):
    try:
        result = subprocess.run(
            ['taskkill', '/F', '/PID', str(pid)],
            capture_output=True,
            text=True,
            encoding='gbk',
            creationflags=CREATE_NO_WINDOW
        )
        return result.returncode == 0
    except Exception as e:
        print(f"关闭进程失败: {e}")
        return False

class PortMonitorApp:
    def __init__(self, root):
        self.root = root
        self.root.title("端口监控")
        self.root.geometry("900x600")
        
        self.ports = []
        self.display_ports = []
        self.show_system = False
        self.search_text = ""
        self.sort_column = None
        self.sort_reverse = False
        self.loading = False
        self.loading_angle = 0
        
        self.create_widgets()
        self.refresh_ports()
    
    def create_widgets(self):
        top_frame = ttk.Frame(self.root, padding="10")
        top_frame.pack(fill=tk.X)
        
        self.search_var = tk.StringVar()
        self.search_var.trace('w', self.on_search_change)
        search_entry = ttk.Entry(top_frame, textvariable=self.search_var, width=30)
        search_entry.pack(side=tk.LEFT, padx=5)
        search_entry.insert(0, "搜索端口或进程...")
        search_entry.bind("<FocusIn>", lambda e: self.clear_search_placeholder())
        search_entry.bind("<FocusOut>", lambda e: self.set_search_placeholder())
        
        self.system_var = tk.BooleanVar()
        system_check = ttk.Checkbutton(top_frame, text="显示系统进程", variable=self.system_var, command=self.on_toggle_system)
        system_check.pack(side=tk.LEFT, padx=5)
        
        # 状态标签
        self.status_label = ttk.Label(top_frame, text="", foreground="gray")
        self.status_label.pack(side=tk.LEFT, padx=10)
        
        refresh_btn = ttk.Button(top_frame, text="刷新", command=self.refresh_ports)
        refresh_btn.pack(side=tk.RIGHT, padx=5)
        
        kill_btn = ttk.Button(top_frame, text="关闭进程", command=self.kill_selected_process)
        kill_btn.pack(side=tk.RIGHT, padx=5)
        
        # 主内容区域（用于叠加加载动画）
        self.content_frame = ttk.Frame(self.root)
        self.content_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)
        
        self.tree = ttk.Treeview(self.content_frame, columns=('protocol', 'port', 'local_addr', 'foreign_addr', 'state', 'pid', 'name', 'type'), show='headings')
        self.tree.heading('protocol', text='协议', command=lambda: self.sort_by_column('protocol'))
        self.tree.heading('port', text='端口号', command=lambda: self.sort_by_column('port'))
        self.tree.heading('local_addr', text='本地地址', command=lambda: self.sort_by_column('local_addr'))
        self.tree.heading('foreign_addr', text='外部地址', command=lambda: self.sort_by_column('foreign_addr'))
        self.tree.heading('state', text='状态', command=lambda: self.sort_by_column('state'))
        self.tree.heading('pid', text='PID', command=lambda: self.sort_by_column('pid'))
        self.tree.heading('name', text='进程名称', command=lambda: self.sort_by_column('name'))
        self.tree.heading('type', text='类型', command=lambda: self.sort_by_column('type'))
        
        self.tree.column('protocol', width=60)
        self.tree.column('port', width=80)
        self.tree.column('local_addr', width=120)
        self.tree.column('foreign_addr', width=150)
        self.tree.column('state', width=80)
        self.tree.column('pid', width=60)
        self.tree.column('name', width=200)
        self.tree.column('type', width=80)
        
        scrollbar = ttk.Scrollbar(self.content_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscroll=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        
        self.tree.pack(fill=tk.BOTH, expand=True)
        
        # 加载动画画布（覆盖在列表上方）
        self.loading_canvas = tk.Canvas(self.content_frame, width=100, height=100, highlightthickness=0)
        self.loading_canvas.place(relx=0.5, rely=0.5, anchor='center')
        self.loading_canvas.place_forget()  # 初始隐藏
    
    def clear_search_placeholder(self):
        if self.search_var.get() == "搜索端口或进程...":
            self.search_var.set("")
    
    def set_search_placeholder(self):
        if not self.search_var.get():
            self.search_var.set("搜索端口或进程...")
    
    def start_loading(self):
        self.loading = True
        self.loading_angle = 0
        self.loading_canvas.place(relx=0.5, rely=0.5, anchor='center')  # 显示加载动画
        self._animate_loading()
    
    def stop_loading(self):
        self.loading = False
        self.loading_canvas.place_forget()  # 隐藏加载动画
        self.loading_canvas.delete("all")
        self.status_label.config(text=f"共 {len(self.display_ports)} 项")
    
    def _animate_loading(self):
        if not self.loading:
            return
        
        # 清除之前的绘制
        self.loading_canvas.delete("all")
        
        # 绘制旋转的圆圈动画
        cx, cy = 50, 40  # 中心点
        radius = 25
        num_dots = 8
        
        for i in range(num_dots):
            angle = self.loading_angle + i * (360 / num_dots)
            x = cx + radius * math.cos(math.radians(angle))
            y = cy + radius * math.sin(math.radians(angle))
            
            # 根据位置计算透明度（越远越淡）
            alpha = 1 - (i / num_dots)
            # 使用灰度模拟透明度
            gray = int(200 - alpha * 150)
            color = f'#{gray:02x}{gray:02x}{gray:02x}'
            
            dot_radius = 4 + alpha * 3
            self.loading_canvas.create_oval(x - dot_radius, y - dot_radius, 
                                            x + dot_radius, y + dot_radius, 
                                            fill=color, outline='')
        
        # 绘制"加载中"文字
        self.loading_canvas.create_text(cx, cy + 45, text="加载中...", fill='#666666', font=('Arial', 10))
        
        self.loading_angle = (self.loading_angle + 15) % 360
        self.root.after(50, self._animate_loading)
    
    def refresh_ports(self):
        # 在后台线程中刷新端口信息
        self.start_loading()
        
        def do_refresh():
            ports = get_port_info()
            # 批量获取进程名称，减少tasklist调用次数
            pids = list(set(p['pid'] for p in ports if p['pid'] > 0))
            pid_names = {}
            for pid in pids:
                pid_names[pid] = get_process_name(pid)
            
            for port in ports:
                port['name'] = pid_names.get(port['pid'], f'未知进程({port["pid"]})')
                port['type'] = '系统' if is_system_process(port['name']) else '用户'
            
            self.ports = ports
            # 在主线程中更新UI
            self.root.after(0, self._finish_refresh)
        
        thread = threading.Thread(target=do_refresh, daemon=True)
        thread.start()
    
    def _finish_refresh(self):
        self.filter_ports()
        self.stop_loading()
    
    def filter_ports(self):
        if not hasattr(self, 'tree') or self.tree is None:
            return
        
        filtered = []
        for port in self.ports:
            if not self.show_system and port['type'] == '系统':
                continue
            
            if self.search_text and self.search_text != "搜索端口或进程...":
                search_lower = self.search_text.lower()
                port_str = str(port['port']).lower()
                name_lower = port['name'].lower()
                if search_lower not in port_str and search_lower not in name_lower:
                    continue
            
            filtered.append(port)
        
        # 去重：同一端口只显示一个（优先显示LISTENING状态）
        seen_ports = {}
        self.display_ports = []
        
        for port in filtered:
            key = (port['port'], port['pid'])
            
            if key not in seen_ports:
                # 第一次遇到，直接添加
                seen_ports[key] = port
                self.display_ports.append(port)
            else:
                # 已存在，比较状态优先级：LISTENING > ESTABLISHED > 其他
                existing = seen_ports[key]
                if port['state'] == 'LISTENING' and existing['state'] != 'LISTENING':
                    # 新的是LISTENING，替换
                    idx = self.display_ports.index(existing)
                    self.display_ports[idx] = port
                    seen_ports[key] = port
        
        self.update_tree()
        
        # 更新状态显示
        if not self.loading:
            self.status_label.config(text=f"共 {len(self.display_ports)} 项")
    
    def update_tree(self):
        for item in self.tree.get_children():
            self.tree.delete(item)
        
        for port in self.display_ports:
            self.tree.insert('', tk.END, values=(
                port['protocol'],
                port['port'],
                port['local_addr'],
                port['foreign_addr'],
                port['state'],
                port['pid'],
                port['name'],
                port['type']
            ))
    
    def on_search_change(self, *args):
        self.search_text = self.search_var.get()
        self.filter_ports()
    
    def on_toggle_system(self):
        self.show_system = self.system_var.get()
        self.filter_ports()
    
    def sort_by_column(self, column):
        # 切换排序方向
        if self.sort_column == column:
            self.sort_reverse = not self.sort_reverse
        else:
            self.sort_column = column
            self.sort_reverse = False
        
        # 根据列类型选择排序键
        def get_sort_key(port):
            val = port.get(column)
            if val is None:
                return ''
            # 数字列按数值排序
            if column in ('port', 'pid'):
                try:
                    return int(val)
                except (ValueError, TypeError):
                    return 0
            # 字符串列按小写排序
            return str(val).lower()
        
        self.display_ports.sort(key=get_sort_key, reverse=self.sort_reverse)
        self.update_tree()
    
    def kill_selected_process(self):
        selected = self.tree.selection()
        if not selected:
            messagebox.showwarning("警告", "请先选择一个进程")
            return
        
        item = self.tree.item(selected[0])
        values = item['values']
        pid = values[5]
        name = values[6]
        process_type = values[7]
        
        if process_type == '系统':
            confirm = messagebox.askyesno("确认关闭", f"您正在尝试关闭系统进程: {name}\n这可能会影响系统稳定性，确定要继续吗？")
        else:
            confirm = messagebox.askyesno("确认关闭", f"确定要关闭进程 {name} (PID: {pid}) 吗？")
        
        if confirm:
            success = kill_process(pid)
            if success:
                messagebox.showinfo("成功", f"进程 {name} 已成功关闭")
                # 直接从列表中移除该PID的所有端口，不重新查询
                self.ports = [p for p in self.ports if p['pid'] != pid]
                self.filter_ports()
            else:
                messagebox.showerror("失败", f"无法关闭进程 {name}\n可能需要管理员权限")

if __name__ == "__main__":
    root = tk.Tk()
    app = PortMonitorApp(root)
    root.mainloop()
