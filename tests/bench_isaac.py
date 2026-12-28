from forma.remote import *
if __name__=='__main__':
    import sys
    root=Path(sys.argv[1]).resolve()
    print('worker',available(),flush=True)
    sc=read(root/'scene.json')
    for b in sc['bodies']:
        if b['joint'] and not b['joint']['hold']:b['joint']['test']='response'
    dump(root/'scene.json',sc)
    print(request(root,root.parent/sys.argv[2],'full',Job(root.parent),config=dict(
          shots=[dict(id=next(b['id'] for b in sc['bodies'] if b['joint']),frames=150,action='cycle')]),timeout=900))
