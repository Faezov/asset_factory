"""Prepare the second test reference from the clothed front-view photograph."""
from pathlib import Path
import cv2
import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
im = np.asarray(Image.open(HERE.parents[1] / 'input/male_linen_shirt.png').convert('RGB'))
# Rough garment outline marked on a 452x480 reference preview. These marks
# describe this photograph only and are never passed to the 3D fitter.
polygon = [(107,82),(153,75),(186,66),(201,63),(207,75),(218,85),(227,92),
           (238,81),(244,68),(251,64),(270,68),(292,74),(339,81),(344,84),
           (340,107),(340,119),(306,120),(280,118),(276,145),(274,171),
           (268,183),(275,202),(257,209),(230,214),(203,211),(175,204),
           (178,188),(181,178),(175,171),(177,150),(169,119),(133,122),(110,118)]
poly=np.rint(np.asarray(polygon)*[im.shape[1]/452,im.shape[0]/480]).astype(np.int32)
mask=np.zeros(im.shape[:2],np.uint8)
cv2.fillPoly(mask,[poly],1)
kernel=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(21,21))
labels=np.where(cv2.dilate(mask,kernel),cv2.GC_PR_BGD,cv2.GC_BGD).astype(np.uint8)
labels[mask>0]=cv2.GC_PR_FGD
labels[cv2.erode(mask,kernel)>0]=cv2.GC_FGD
cv2.setRNGSeed(71)
cv2.grabCut(im,labels,None,np.zeros((1,65)),np.zeros((1,65)),5,cv2.GC_INIT_WITH_MASK)
alpha=Image.fromarray((labels%2*255).astype(np.uint8))
result=Image.fromarray(im).convert('RGBA')
result.putalpha(alpha)
box=alpha.getbbox()
result=result.crop(box)
side=int(max(result.size)*1.15)
out=Image.new('RGBA',(side,side),(255,255,255,0))
out.paste(result,((side-result.width)//2,(side-result.height)//2))
out.save(HERE/'belted_shirt.png')
