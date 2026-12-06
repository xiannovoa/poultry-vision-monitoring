"""Local integration of the frozen YOLO detector with Xian's Phase A manifest."""
import argparse, csv, math
from pathlib import Path
from collections import Counter
from generar_ventanas_yolo import metadata


def choose(boxes, mx, my):
    ranked=sorted((math.hypot((b[0]+b[2])/2-mx,(b[1]+b[3])/2-my),i) for i,b in enumerate(boxes))
    if not ranked: return None,None,None,'sin_deteccion','ninguna_caja'
    d,i=ranked[0]; second=ranked[1][0] if len(ranked)>1 else None
    b=boxes[i]; reasons=[]
    if d>200: reasons.append('distancia_mayor_200px')
    if second is not None and second-d<80: reasons.append('candidatos_proximos')
    if b[2]-b[0]>800 or b[3]-b[1]>800: reasons.append('caja_mayor_ventana')
    return i,d,second,'dudoso' if reasons else 'ok',';'.join(reasons)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--frames',type=Path); p.add_argument('--manifest',type=Path)
    p.add_argument('--weights',type=Path); p.add_argument('--output',type=Path)
    p.add_argument('--self-test',action='store_true'); a=p.parse_args()
    if a.self_test:
        assert choose([],400,400)[3]=='sin_deteccion'
        assert choose([[350,350,450,450],[700,700,780,780]],400,400)[3]=='ok'
        assert choose([[350,350,450,450],[390,390,490,490]],400,400)[3]=='dudoso'
        assert choose([[700,700,780,780]],400,400)[3]=='dudoso'
        assert choose([[0,0,900,900]],450,450)[3]=='dudoso'
        print('AUTOPRUEBA EMPAREJAMIENTO CORRECTA'); return
    if not all((a.frames,a.manifest,a.weights,a.output)): p.error('Faltan argumentos')
    if a.output.exists(): p.error('La salida ya existe; no se sobrescribe')
    from PIL import Image, ImageDraw
    import numpy as np
    from ultralytics import YOLO
    with a.manifest.open(encoding='utf-8-sig',newline='') as f: rows=list(csv.DictReader(f))
    names=[r['source_frame_name'] for r in rows]
    if len(rows)!=42 or len(set(names))!=42 or len({r['animal_id'] for r in rows})!=15: raise ValueError('Manifest inesperado')
    index={}
    for path in a.frames.rglob('*'):
        if path.is_file() and path.name in names:
            if path.name in index: raise ValueError('Fotograma duplicado: '+path.name)
            index[path.name]=path
    if set(names)!=set(index): raise ValueError('Faltan fotogramas: '+str(set(names)-set(index)))
    for r in rows:
        x,y,w,h,W,H=[int(r[k]) for k in ('crop_x_px','crop_y_px','crop_width_px','crop_height_px','frame_width_px','frame_height_px')]
        if (w,h,W,H)!=(800,800,3840,2160) or not (0<=x<=W-w and 0<=y<=H-h): raise ValueError('Geometria manual invalida')
        with Image.open(index[r['source_frame_name']]) as im:
            if im.size!=(W,H): raise ValueError('Dimensiones incorrectas: '+r['source_frame_name'])
    model=YOLO(str(a.weights))
    if len(model.names)!=1 or str(model.names[0]).lower()!='pollo': raise ValueError('Modelo inesperado')
    a.output.mkdir(parents=True); crops=a.output/'recortes'; crops.mkdir(); review=a.output/'revision'; review.mkdir()
    fields='animal_id,image_name,crop_name,status,reason,det_id,conf,distance_px,second_distance_px,n_detections,bbox_x,bbox_y,bbox_w,bbox_h,win_x0,win_y0,win_side,box_in_win_x,box_in_win_y,ventana_desplazada,toca_borde'.split(',')
    counts=Counter()
    with (a.output/'integracion.csv').open('x',encoding='utf-8',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=fields); writer.writeheader()
        for r in rows:
            name=r['source_frame_name']; x,y=int(r['crop_x_px']),int(r['crop_y_px']); mx,my=x+400,y+400
            with Image.open(index[name]) as src: im=src.convert('RGB')
            W,H=im.size
            pred=model.predict(source=np.ascontiguousarray(np.asarray(im)[:,:,::-1]),imgsz=1280,conf=.5,iou=.5,max_det=300,device=0,verbose=False,save=False)[0]
            if tuple(pred.orig_shape)!=(H,W): raise RuntimeError('Coordenadas invalidas')
            boxes=pred.boxes.xyxy.cpu().numpy().tolist(); scores=pred.boxes.conf.cpu().numpy().tolist()
            i,d,s,status,reason=choose(boxes,mx,my)
            out=dict(animal_id=r['animal_id'],image_name=name,crop_name='',status=status,reason=reason,n_detections=len(boxes))
            overlay=im.copy(); draw=ImageDraw.Draw(overlay)
            draw.rectangle((x,y,x+800,y+800),outline='cyan',width=9)
            draw.ellipse((mx-12,my-12,mx+12,my+12),fill='cyan')
            for j,b in enumerate(boxes):
                draw.rectangle(tuple(b),outline='lime' if j==i else 'orange',width=9)
            if i is not None:
                m=metadata(boxes[i],W,H); x0,y0=m['win_x0'],m['win_y0']; cropname=Path(name).stem+'_yolo.png'
                crop=im.crop((x0,y0,x0+800,y0+800)); assert crop.size==(800,800) and crop.mode=='RGB'
                crop.save(crops/cropname)
                out.update(m,crop_name=cropname,det_id=i+1,conf=scores[i],distance_px=round(d,2),second_distance_px='' if s is None else round(s,2))
                draw.rectangle((x0,y0,x0+800,y0+800),outline='magenta',width=6)
            overlay.thumbnail((1280,720)); overlay.save(review/(Path(name).stem+'.jpg'),quality=92)
            writer.writerow(out); counts[status]+=1; print(name,status,reason)
    assert sum(counts.values())==42
    (a.output/'COMPLETADO.txt').write_text(str(dict(counts)),encoding='utf-8')
    print('RESUMEN:',dict(counts))

if __name__=='__main__': main()
