"""Generate native RGB 800x800 crops from YOLO detections. Local use only."""
import argparse
import csv
import math
from pathlib import Path

SIDE = 800
FIELDS = ['crop_name','image_name','det_id','conf','bbox_x','bbox_y','bbox_w','bbox_h','win_x0','win_y0','win_side','box_in_win_x','box_in_win_y','ventana_desplazada','toca_borde']


def ventana(W, H, cx, cy, L=SIDE):
    if W < L or H < L:
        raise ValueError('Fotograma menor que la ventana solicitada')
    ix, iy = round(cx-L/2), round(cy-L/2)
    return min(max(ix,0),W-L), min(max(iy,0),H-L)


def metadata(box, W, H):
    x1,y1,x2,y2 = map(float,box)
    if not all(map(math.isfinite,(x1,y1,x2,y2))) or not (0 <= x1 < x2 <= W and 0 <= y1 < y2 <= H):
        raise ValueError(f'Caja invalida: {box}')
    cx,cy = (x1+x2)/2,(y1+y2)/2
    x0,y0 = ventana(W,H,cx,cy)
    return dict(bbox_x=x1,bbox_y=y1,bbox_w=x2-x1,bbox_h=y2-y1,
                win_x0=x0,win_y0=y0,win_side=SIDE,
                box_in_win_x=x1-x0,box_in_win_y=y1-y0,
                ventana_desplazada=int((x0,y0)!=(round(cx-SIDE/2),round(cy-SIDE/2))),
                toca_borde=int(min(x1,y1,W-x2,H-y2)<=5))


def self_test():
    from PIL import Image
    assert ventana(3840,2160,1920,1080)==(1520,680)
    assert ventana(3840,2160,20,30)==(0,0)
    assert ventana(3840,2160,3800,2130)==(3040,1360)
    assert metadata([0,5,100,200],3840,2160)['toca_borde']==1
    assert metadata([0,5,100,200],3840,2160)['ventana_desplazada']==1
    m=metadata([1800,900,2100,1200],3840,2160)
    assert m['win_x0']==1550 and m['win_y0']==650 and m['box_in_win_x']==250
    im=Image.new('RGB',(3840,2160),(12,34,56))
    im.putpixel((1550,650),(255,0,17))
    crop=im.crop((1550,650,2350,1450))
    assert crop.size==(800,800) and crop.mode=='RGB' and crop.getpixel((0,0))==(255,0,17)
    print('AUTOPRUEBA GEOMETRIA Y RGB CORRECTA')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--weights',type=Path)
    p.add_argument('--images',type=Path)
    p.add_argument('--output',type=Path)
    p.add_argument('--conf',type=float,default=.5)
    p.add_argument('--iou',type=float,default=.5)
    p.add_argument('--imgsz',type=int,default=1280)
    p.add_argument('--device',default='0')
    p.add_argument('--limit',type=int,default=None,help='Optional deterministic smoke test on first N images')
    p.add_argument('--self-test',action='store_true')
    args=p.parse_args()
    if args.self_test:
        self_test(); return
    if not all((args.weights,args.images,args.output)):
        p.error('--weights, --images y --output son obligatorios')
    if not (0 < args.conf <= 1 and 0 < args.iou <= 1 and args.imgsz>0 and (args.limit is None or args.limit>0)):
        p.error('Parametros invalidos')
    if not args.weights.is_file() or not args.images.is_dir():
        p.error('No existe el modelo o la carpeta de fotogramas')
    if args.output.exists():
        p.error('La carpeta de salida ya existe; no se sobrescribe')
    from PIL import Image
    import numpy as np
    from ultralytics import YOLO
    paths=sorted((f for f in args.images.iterdir() if f.is_file() and f.suffix.lower() in {'.png','.jpg','.jpeg','.bmp','.tif','.tiff','.webp'}),key=lambda f:f.name.casefold())
    if args.limit is not None: paths=paths[:args.limit]
    if not paths or len({f.stem.casefold() for f in paths})!=len(paths):
        p.error('Sin imagenes o nombres base duplicados')
    model=YOLO(str(args.weights))
    if len(model.names)!=1 or str(model.names[0]).lower()!='pollo':
        raise ValueError(f'Se esperaba una clase pollo: {model.names}')
    args.output.mkdir(parents=True,exist_ok=False)
    crops=args.output/'images'; crops.mkdir()
    total=0
    # A completion marker is written only after all images and CSVs are closed.
    with (args.output/'ventanas.csv').open('x',encoding='utf-8',newline='') as csvf, (args.output/'fotogramas.csv').open('x',encoding='utf-8',newline='') as ff:
        writer=csv.DictWriter(csvf,fieldnames=FIELDS); writer.writeheader()
        frames=csv.DictWriter(ff,fieldnames=['image_name','detections']); frames.writeheader()
        for path in paths:
            with Image.open(path) as src:
                im=src.convert('RGB')
            W,H=im.size
            if (W,H)!=(3840,2160):
                raise ValueError(f'{path.name}: se esperaba fotograma original 3840x2160, recibido {W}x{H}')
            # Ultralytics expects BGR for numpy sources. Crop the untouched RGB image.
            bgr=np.ascontiguousarray(np.asarray(im)[:,:,::-1])
            result=model.predict(source=bgr,imgsz=args.imgsz,conf=args.conf,iou=args.iou,max_det=300,device=args.device,verbose=False,save=False)[0]
            if tuple(result.orig_shape)!=(H,W): raise RuntimeError('Coordenadas no corresponden al fotograma original')
            boxes=result.boxes.xyxy.cpu().numpy(); scores=result.boxes.conf.cpu().numpy()
            count=0
            for box,score in zip(boxes,scores):
                if float(score)<args.conf: continue
                count+=1
                m=metadata(box,W,H)
                name=f'{path.stem}_d{count:04d}.png'
                x,y=m['win_x0'],m['win_y0']
                crop=im.crop((x,y,x+SIDE,y+SIDE))
                with (crops/name).open('xb') as f: crop.save(f,format='PNG')
                writer.writerow(dict(crop_name=name,image_name=path.name,det_id=count,conf=float(score),**m))
                total+=1
            frames.writerow(dict(image_name=path.name,detections=count))
            print(f'{path.name}: {count} ventanas',flush=True)
    # Verify saved files and metadata count, including no-detection frames.
    with (args.output/'ventanas.csv').open(encoding='utf-8',newline='') as f:
        rows=list(csv.DictReader(f))
    if len(rows)!=total or len(list(crops.glob('*.png')))!=total: raise RuntimeError('Recuento incoherente')
    for row in rows:
        with Image.open(crops/row['crop_name']) as im:
            if im.size!=(SIDE,SIDE) or im.mode!='RGB': raise RuntimeError('Recorte invalido')
            im.verify()
    (args.output/'COMPLETADO.txt').write_text(f'Fotogramas: {len(paths)}\nVentanas: {total}\nconf={args.conf}\niou={args.iou}\nimgsz={args.imgsz}\nweights={args.weights}\n',encoding='utf-8')
    print(f'VALIDACION CORRECTA: {len(paths)} fotogramas, {total} ventanas RGB 800x800')
    print(f'Salida: {args.output.resolve()}')

if __name__=='__main__': main()
