from pathlib import Path
import sys, time, csv, math, struct, os, shutil
from datetime import datetime
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'vendor'))
import serial
from serial.tools.list_ports import comports

def request(span):
    q=bytes([1,109,8,1,255,2,span])
    return q+bytes([sum(q)%256])

def decode(b,L,unit):
    if not b: raise ValueError('未收到回應')
    if len(b)!=13 or b[:3]!=bytes([1,141,13]): raise ValueError('封包長度或格式異常')
    if sum(b[:-1])%256!=b[-1]: raise ValueError('校驗錯誤')
    if b[3]: raise ValueError('狀態碼 '+str(b[3]))
    a,c,angle,temp=struct.unpack('>HHhh',b[4:12])
    scale=0.1 if unit=='mm' else 1
    l,r=a*scale,c*scale
    if not a*c or abs(l-r)>L+1e-6 or l+r<L or abs(angle)>90:
        raise ValueError('距離或角度異常，請確認間距及單位')
    x=(l*l-r*r)/(2*L)
    y=math.sqrt(max(0,l*l-(x+L/2)**2))
    signed=abs(angle)*((a>c)-(a<c))
    return a,c,angle,temp/10,l,r,signed,x,y,math.hypot(x,y)

BG='#0a1727'; PANEL='#12263a'; WHITE='#ecf6ff'; MUTED='#a5bfd3'
TEAL='#49e3c2'; GOLD='#ffc268'; BLUE='#6fb8ff'
class App:
    def __init__(self,w):
        self.w=w; w.title('C01B  |  水下定位工作站');w.geometry('1100x740');w.minsize(900,650);w.configure(bg=BG)
        self.port=self.file=self.path=None; self.rows=[];self.current=None;self.running=False;self.timer=None
        def bar():
            f=tk.Frame(w,bg=BG);f.pack(fill='x',padx=16,pady=5);return f
        def label(f,s,size=11,color=WHITE):
            t=tk.Label(f,text=s,font=('Microsoft JhengHei UI',size,'bold'),bg=BG,fg=color)
            t.pack(side='left',padx=4);return t
        f=bar();label(f,'C01B   /   水下定位',17,TEAL);self.status=label(f,'待機 ｜ 尚未開啟串口',11)
        f=bar();self.options=[]
        def choice(name,values,v,width):
            label(f,name,10,MUTED)
            t=ttk.Combobox(f,values=values,width=width,state='readonly');t.set(v);t.pack(side='left',padx=3);self.options.append(t);return t
        self.source=choice('來源',['實機','回放'],'實機',6)
        self.com=choice('主機',[],'COM4',8)
        self.refresh()
        self.scan=ttk.Button(f,text='重掃',width=5,command=self.refresh);self.scan.pack(side='left')
        self.span=choice('間距 cm',[30,40,50],30,5)
        self.unit=choice('原始單位',['mm','cm'],'mm',5)
        self.period=choice('週期 s',[2.2,3.2,5],3.2,5)
        f=bar()
        self.go=tk.Button(f,text='▶  開始',font=('Microsoft JhengHei UI',11,'bold'),bg=TEAL,fg=BG,width=12,command=self.toggle);self.go.pack(side='left',padx=4)
        ttk.Button(f,text='另存 CSV',command=self.export).pack(side='left',padx=5)
        ttk.Button(f,text='開啟紀錄資料夾',command=self.folder).pack(side='left')
        self.count=label(f,'每次開始自動建立 CSV',10,MUTED)
        self.canvas=tk.Canvas(w,bg=BG,highlightthickness=0);self.canvas.pack(fill='both',expand=True,padx=16)
        self.canvas.bind('<Configure>',lambda e:self.draw())
        label(bar(),'主機在左、副機在右 ｜ 假設基站在前方且同深度，無法區分前後 ｜ mm 為實測推定，請用捲尺校準',10,MUTED)
        self.log=ROOT/'logs';w.protocol('WM_DELETE_WINDOW',self.close)
    def refresh(self):
        self.com['values']=sorted({p.device for p in comports()}|{'COM4'})
    def folder(self):
        self.log.mkdir(exist_ok=True);os.startfile(self.log)
    def export(self):
        if not self.path:return messagebox.showinfo('CSV','請先開始測試或回放')
        dst=filedialog.asksaveasfilename(defaultextension='.csv',initialfile=self.path.name,filetypes=[('CSV','*.csv')])
        if dst and Path(dst).resolve()!=self.path.resolve():
            try:shutil.copyfile(self.path,dst)
            except OSError as e:messagebox.showerror('無法儲存',str(e))
    def toggle(self):
        if self.running:return self.stop()
        try:
            self.demo=self.source.get()=='回放'
            self.L=30 if self.demo else int(self.span.get())
            self.u='mm' if self.demo else self.unit.get()
            self.dt=float(self.period.get()); self.q=request(self.L)
            if self.demo:
                with open(ROOT/'demo.csv') as f:self.frames=[bytes.fromhex(r['COM4_RX'].replace('-','')) for r in csv.DictReader(f)]
            else:
                self.port=serial.Serial(self.com.get(),115200,timeout=0,write_timeout=.4)
            self.mode='DEMO' if self.demo else self.com.get()
            self.log.mkdir(exist_ok=True)
            path=self.log/(self.mode+datetime.now().strftime('_%Y%m%d_%H%M%S_%f.csv'))
            self.file=path.open('x',encoding='utf-8-sig',newline='');self.path=path
            self.writer=csv.writer(self.file)
            self.writer.writerow('local_time,elapsed_s,source,span_cm,raw_unit,status,command_hex,response_hex,main_raw,secondary_raw,angle_raw,temp_C,main_cm,secondary_cm,signed_deg,x_right_cm,y_forward_cm,center_cm'.split(','))
            self.file.flush()
            self.running=True;self.rows=[];self.current=None;self.good=self.total=0
            for t in self.options+[self.scan]:t.configure(state='disabled')
            self.go.configure(text='■  停止',bg=GOLD);self.status.configure(text='準備中…')
            self.count.configure(text=path.name);self.draw()
            self.t0=time.monotonic();self.next=self.t0+.3;self.waiting=False;self.tick()
        except Exception as e:self.stop(str(e))
    def tick(self):
        self.timer=None
        try:
            now=time.monotonic()
            if self.demo:
                if now>=self.next:
                    self.record(self.frames[self.total]);self.next=now+.65
                    if self.total==len(self.frames):return self.stop('回放完成 ｜ 30 cm · mm')
            elif not self.waiting and now>=self.next:
                self.port.reset_input_buffer();self.buf=bytearray();self.port.write(self.q)
                self.waiting=True;self.next=now+self.dt;self.deadline=now+1.95
            elif self.waiting:
                self.buf.extend(self.port.read(self.port.in_waiting))
                i=self.buf.find(b'\x01\x8d\x0d')
                if i>=0 and len(self.buf)>=i+13:
                    self.record(bytes(self.buf[i:i+13]));self.waiting=False
                elif now>=self.deadline:
                    self.record(bytes(self.buf));self.waiting=False
            self.timer=self.w.after(35,self.tick)
        except Exception as e:self.stop(str(e))
    def record(self,b):
        self.total+=1;elapsed=round(time.monotonic()-self.t0,3)
        try:
            data=decode(b,self.L,self.u);self.good+=1;state='OK'
        except ValueError as e:data=None;state=str(e)
        self.current=data;self.rows.append(data);self.rows=self.rows[-60:]
        self.writer.writerow([datetime.now().isoformat(timespec='milliseconds'),elapsed,self.mode,self.L,self.u,state,self.q.hex(' '),b.hex(' ')]+([round(x,4) for x in data] if data else ['']*10))
        self.file.flush()
        self.status.configure(text=f'{self.mode}  /  {self.L} cm · {self.u}    {state}',fg=TEAL if data else GOLD)
        self.count.configure(text=f'有效 {self.good} / {self.total}   ·   {self.path.name}')
        self.draw()
    def stop(self,msg='已停止'):
        if self.timer:self.w.after_cancel(self.timer);self.timer=None
        self.running=False
        for obj in [self.port,self.file]:
            if obj:
                try:obj.close()
                except OSError as e:msg=str(e)
        self.port=self.file=None
        for t in self.options:t.configure(state='readonly')
        self.scan.configure(state='normal');self.go.configure(text='▶  開始',bg=TEAL)
        self.status.configure(text=msg,fg=GOLD)
    def close(self):
        self.stop();self.w.destroy()
    def draw(self):
        c=self.canvas;c.delete('all');W,H=c.winfo_width(),c.winfo_height()
        if W<500:return
        def txt(x,y,s,col=WHITE,size=11,anchor='w'):
            c.create_text(x,y,text=s,fill=col,font=('Microsoft JhengHei UI',size,'bold'),anchor=anchor)
        def line(*args,col='#294258'):c.create_line(*args,fill=col,width=2)
        def panel(x,y,w,h):c.create_rectangle(x,y,x+w,y+h,fill=PANEL,width=0)
        d=self.current
        vals=['—']*5
        if d:
            a,c2,ang,t,l,r,z,x,y,dist=d
            side='左' if l<r else '右' if l>r else '中央'
            vals=[f'{side}  {abs(z)}°',f'{dist:.1f}',f'{l:.1f}',f'{r:.1f}',f'{t:.1f} °C']
        for i,(name,val) in enumerate(zip(['基站方向','中心距離 cm','主機距離 cm','副機距離 cm','主機溫度'],vals)):
            u=i*W/5;panel(u,0,W/5-6,84);txt(u+14,20,name,MUTED,10);txt(u+14,55,val,[TEAL,WHITE,BLUE,GOLD,WHITE][i],19)
        P=W*.46;panel(0,96,P,H-96);txt(16,120,'基站位置   /   俯視圖')
        mid=P/2;base=H-60
        if d:
            txt(16,150,f'左右 X {x:+.1f} cm     前方 Y {y:.1f} cm',TEAL)
            radius=max(50,math.ceil(dist/25)*25);k=min(mid-26,base-181)/radius
            for j in range(1,5):
                rad=k*radius*j/4
                c.create_arc(mid-rad,base-rad,mid+rad,base+rad,start=0,extent=180,style='arc',outline='#375269')
            line(mid,base,mid,base-radius*k)
            txt(P-12,120,f'量程 {radius} cm',MUTED,9,'e')
            bx,by=mid+k*x,base-k*y
            for s,color in [(-1,BLUE),(1,GOLD)]:
                sx=mid+s*self.L*k/2;line(sx,base,bx,by,col=color)
                c.create_oval(sx-6,base-6,sx+6,base+6,fill=color)
                txt(mid+s*42,base+25,'主機' if s<0 else '副機',color,10,'center')
            c.create_oval(bx-8,by-8,bx+8,by+8,fill=TEAL)
            txt(bx,by-17,'基站',TEAL,10,'center')
        else:txt(mid,H*.57,'等待有效測量',MUTED,12,'center')
        X=P+12;h=(H-108)/2
        for j in range(2):
            top=96+j*(h+12);panel(X,top,W-X,h)
            txt(X+14,top+23,'距離 cm' if not j else '方向 °   /   左負右正')
            if not j:
                txt(W-150,top+23,'● 主機',BLUE);txt(W-80,top+23,'● 副機',GOLD)
            else:txt(W-12,top+23,'最近 60 筆',MUTED,9,'e')
            series=[(4,BLUE),(5,GOLD)] if not j else [(6,TEAL)]
            values=[row[i] for row in self.rows if row for i,_ in series]
            lo,hi=(0,max(50,math.ceil(max(values,default=100)/10)*10)) if not j else (-90,90)
            left=X+52;right=W-18;bottom=top+h-30
            for n in range(5):
                yy=bottom-n*(h-83)/4;line(left,yy,right,yy);txt(left-7,yy,f'{lo+n*(hi-lo)/4:g}',MUTED,9,'e')
            for i,color in series:
                prev=None
                for n,row in enumerate(self.rows):
                    if not row:prev=None;continue
                    xx=left+n*(right-left)/max(9,len(self.rows)-1);yy=bottom-(row[i]-lo)/(hi-lo)*(h-83)
                    if prev:line(*prev,xx,yy,col=color)
                    c.create_oval(xx-2,yy-2,xx+2,yy+2,fill=color,outline=color);prev=(xx,yy)
            if self.rows:txt(left,bottom+15,f'樣本 {self.total-len(self.rows)+1} – {self.total}',MUTED,9)
if __name__=='__main__':
    root=tk.Tk();App(root);root.mainloop()
