"""Cold per-object reconstruction, disposable rendering and staged review."""
from .controller import Controller,check_preflight
from .common import BASE,read,sha,dump,require
from .planning import ingest
from .director import plan_scene
from .drafting import Studio

class Express(Controller):
    def prepare(self,photo,info):
        self.job.freeze_actions=self.settings['freeze_actions']
        self.job.priorities=dict(brief=self.settings.get('brief',''))
        # The scheduler uses the frozen action inventory to coordinate dependent assemblies.
        if self.job.freeze_actions:
            from .agents import Scheduler
            self.schedule=Scheduler(self,photo,info)
        else:
            survey,plan=plan_scene(self.brain,photo,info)
            self.work=Studio(self.brain,photo,survey,plan)
            self.work.author_all()
    def operate(self,image):
        import subprocess
        from .compute import preflight
        job=self.job
        check_preflight(job)
        cfg=read(job.root/'workflow.json')
        if cfg['mode']=='resume_exact':
            require(cfg.get('exact_parent') and self.brain.recovery,'no verified exact receipts')
            job.event('resume.ready',source=cfg['exact_parent'],count=len(self.brain.recovery),digest=cfg['parent_digest'])
        else:require(not self.brain.recovery,'cached request in compact mode')
        backend=preflight()
        require(backend==cfg['renderer'],'render settings changed')
        job.event('compute.ready',host=backend['backend'],device=backend['device'])
        photo,info=ingest(job,image)
        self.prepare(photo,info)
        from .adaptive import run_stages
        return run_stages(self)
