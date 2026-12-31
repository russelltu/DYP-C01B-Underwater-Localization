import csv, os, sys, time
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox
from tkinter.scrolledtext import ScrolledText
import serial
from serial.tools.list_ports import comports

LOG = Path(__file__).resolve().parent / "logs"
def hx(b):
    return b.hex(" ").upper()

def parse(buf, expired=False):
    while len(buf)>=3:
        a,c,n=buf[:3]
        if not (1<=a<=254 and ((c in (0x8a,0x8b) and n==6) or
                (c==0x8e and 6<=n<=23) or (c,n) in [(140,11),(141,13)])):
            del buf[0]
            continue
        if len(buf)<n:
            if not expired: return
            del buf[0]
            continue
        f=bytes(buf[:n])
        if sum(f[:-1])%256!=f[-1]:
            del buf[0]
            yield '校驗錯誤',f
            continue
        del buf[:n]
        yield ('異常狀態' if f[3] else {139:'單位元組',142:'多位元組',138:'發送回覆',140:'定位',141:'糾偏'}[c]),f
    if expired: buf.clear()

class Receiver:
    def __init__(self,r):
        self.r=r
        self.dev=self.file=None
        self.buf=bytearray()
        r.title('ORCA   /   C01B 水聲接收器')
        r.geometry('940x590')
        r.minsize(760,460)
        r.configure(bg='#edf3f6')
        r.option_add('*Font','{Microsoft JhengHei UI} 11')
        def label(s,bg,fg,size):
            w=tk.Label(r,text=s,bg=bg,fg=fg,font=('Microsoft JhengHei UI',size,'bold'),anchor='w',padx=18,pady=9)
            w.pack(fill='x')
            return w
        label('ORCA    /    C01B     水聲接收監測      •      RX ONLY','#102941','white',15)
        bar=ttk.Frame(r,padding=12)
        bar.pack(fill='x')
        def add(w):
            w.pack(side='left',padx=4)
            return w
        self.port=add(ttk.Combobox(bar,width=9,state='readonly'))
        self.speed=add(ttk.Combobox(bar,width=9,state='readonly',values=(115200,76800,57600,38400,19200,14400,9600,4800)))
        self.speed.current(0)
        add(ttk.Label(bar,text='8N1'))
        self.scan=add(ttk.Button(bar,text='重新掃描',command=self.refresh))
        self.go=add(ttk.Button(bar,text='開始接收',command=self.start))
        add(ttk.Button(bar,text='停止',command=self.stop))
        add(ttk.Button(bar,text='開啟紀錄',command=lambda:os.startfile(LOG)))
        self.state=label('待機','#d6e7ef','#163d58',11)
        self.count=label('尚未開始','#edf3f6','#173553',12)
        self.last=label('等待有效資料','#ffffff','#007063',13)
        label('時間                         類型                  封包與資料','#edf3f6','#466178',10)
        self.box=ScrolledText(r,bg='#102941',fg='#c1d3e4',font=('Consolas',11),padx=10,pady=8,state='disabled',wrap='char')
        self.box.pack(fill='both',expand=True,padx=14,pady=(0,12))
        self.box.tag_config('ok',foreground='#71efce')
        self.box.tag_config('err',foreground='#ffbd85')
        LOG.mkdir(exist_ok=True)
        self.refresh()
        r.protocol('WM_DELETE_WINDOW',self.close)
        r.after(30,self.poll)

    def refresh(self):
        ports=sorted(p.device for p in comports())
        self.port.configure(values=ports)
        if self.port.get() not in ports: self.port.set('COM4' if 'COM4' in ports else next(iter(ports),''))
    def start(self):
        if self.dev or not self.port.get(): return
        p=self.port.get()
        try:
            self.dev=serial.Serial(p,int(self.speed.get()),timeout=0)
            path=LOG/datetime.now().strftime(f'%Y%m%d_%H%M%S_%f_{p}.csv')
            self.file=path.open('x',newline='',encoding='utf-8-sig')
            self.csv=csv.writer(self.file)
            self.csv.writerow(['time','port','baud','type','raw_hex','payload_hex','decimal_bytes','utf8'])
            self.file.flush()
        except Exception as e:
            self.stop()
            messagebox.showerror('無法開始接收',str(e))
            return
        self.buf.clear()
        self.total=self.ok=self.err=0
        self.tick=time.monotonic()
        for w in [self.port,self.speed,self.go,self.scan]: w.configure(state='disabled')
        self.state.config(text=f'●  監聽中    {p}     /     {self.speed.get()} bps       {path.name}',bg='#cef4e6')
        self.last.config(text='等待有效資料')
        self.show('——  '+path.name+'  ——')
        self.stats()
    def stats(self):
        self.count.config(text=f'串口輸入   {self.total} B          有效接收   {self.ok} 包          校驗或狀態異常   {self.err} 次')
    def show(self,s,tag=''):
        b=self.box
        b.configure(state='normal')
        b.insert('end',s+'\n',tag)
        if int(b.index('end').split('.')[0])>1200: b.delete('1.0','101.0')
        b.see('end')
        b.configure(state='disabled')
    def record(self,kind,raw):
        t=datetime.now().isoformat(timespec='milliseconds')
        valid=kind in ('單位元組','多位元組')
        data=raw[4:-1] if valid else b''
        nums=' '.join(map(str,data))
        s=data.decode('utf8',errors='replace')
        if not s.isprintable() or '�' in s: s=''
        self.csv.writerow([t,self.port.get(),self.speed.get(),kind,hx(raw),hx(data),nums,("'"+s if s.startswith(('=','+','-','@')) else s)])
        self.file.flush()
        extra=''
        tag=''
        if valid:
            self.ok+=1
            extra=f'   HEX {hx(data)}   DEC {nums}   {s}'
            self.last.config(text=f'{t[11:]}   {kind}    {hx(data)}   {s}')
            tag='ok'
        elif kind in ('校驗錯誤','異常狀態'):
            self.err+=1
            tag='err'
        self.show(f'{t[11:]}   {kind:<8}  {hx(raw)}{extra}',tag)
    def poll(self):
        try:
            if self.dev:
                chunk=self.dev.read(1024)
                if chunk:
                    self.total+=len(chunk)
                    self.tick=time.monotonic()
                    self.record('RAW',chunk)
                    self.buf.extend(chunk)
                if chunk or (self.buf and time.monotonic()-self.tick>.4):
                    for kind,f in parse(self.buf,not chunk): self.record(kind,f)
                    self.stats()
        except Exception as e:
            self.stop()
            self.show(str(e),'err')
            self.state.config(text='接收中斷，請檢查串口與紀錄檔',bg='#ffdfcc')
        self.r.after(30,self.poll)
    def stop(self):
        for obj in (self.dev,self.file):
            if obj:
                try: obj.close()
                except OSError as e: self.show(str(e),'err')
        self.dev=self.file=None
        for w in [self.port,self.speed]: w.configure(state='readonly')
        for w in [self.go,self.scan]: w.configure(state='normal')
        self.state.config(text='已停止，串口已釋放',bg='#d6e7ef')
    def close(self):
        self.stop()
        self.r.destroy()

if __name__=='__main__':
    root=tk.Tk()
    app=Receiver(root)
    if '--start' in sys.argv and app.port.get()=='COM4': app.start()
    root.mainloop()
