from forma.dynamics import *
from forma.usd import export
root=Path(sys.argv[1]).resolve()
sc=read(root/'scene.json')
export(root)
print(test(Job(root.parent),root,sc,'full')[1]['issues'][:4])
