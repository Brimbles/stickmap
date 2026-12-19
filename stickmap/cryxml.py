import struct, xml.etree.ElementTree as ET
def parse(b):
    assert b[:8]==b'CryXmlB\0'
    (fs,ntp,nc,atp,ac,ctp,cc,sdp,sds)=struct.unpack_from('<9I',b,8)
    def s(o):
        e=b.index(b'\0',sdp+o); return b[sdp+o:e].decode('utf8','replace')
    nodes=[struct.unpack_from('<IIHHIIII',b,ntp+i*28) for i in range(nc)]
    attrs=[struct.unpack_from('<II',b,atp+i*8) for i in range(ac)]
    kids=struct.unpack_from('<%dI'%cc,b,ctp)
    els=[]
    for (t,c,na,nk,par,fa,fc,_) in nodes:
        e=ET.Element(s(t)); 
        for k,v in attrs[fa:fa+na]: e.set(s(k),s(v))
        txt=s(c)
        if txt: e.text=txt
        els.append(e)
    for i,(t,c,na,nk,par,fa,fc,_) in enumerate(nodes):
        for k in kids[fc:fc+nk]: els[i].append(els[k])
    return els[0]
if __name__=='__main__':
    import sys
    r=parse(open(sys.argv[1],'rb').read()); ET.indent(r); open(sys.argv[2],'w').write(ET.tostring(r,encoding='unicode'))
