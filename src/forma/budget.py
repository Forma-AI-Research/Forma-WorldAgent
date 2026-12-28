"""Per-run cost reservation. Internal accounting is in tenths of a microdollar."""
import time,threading
from .common import dump,require,encode

def charge(usage):
    i=usage.get('input_tokens',0)
    o=usage.get('output_tokens',0)
    d=usage.get('input_tokens_details') or {}
    cached=d.get('cached_tokens',0) or 0
    written=d.get('cache_write_tokens')
    require(0<=cached<=i<=272000 and o>=0,'invalid usage or long context')
    # Default 30-minute write, assume all non-hits are writes if omitted.
    w=i-cached if written is None else written
    require(0<=w<=i-cached,'inconsistent cache receipt')
    value=80*(i-w-cached)+4*cached+100*w+400*o
    return dict(cache_write_tokens=written,
                cache_write_estimated=written is None,standard_usd=round(value/1e7,7),
                ceiling_usd=round((100*i+400*o)/1e7,7))
class Limit(RuntimeError):pass
def estimate(prompt,schema,instructions,descriptions,sizes=None):
    # Byte bound on text, plus generous overhead per 32px patch in the
    # actual JPEG. Keep the high-detail cap even for very wide sources.
    images=len(descriptions)*5200
    if sizes is not None:
        require(len(sizes)==len(descriptions),'missing image dimensions')
        images=sum(min(5200,420+2*((w+31)//32)*((h+31)//32)) for w,h in sizes)
    return 1200+len(encode([prompt,schema,instructions,descriptions]).encode('utf8'))+images
class Ledger:
    def __init__(self,job,limit=None):
        self.job=job
        self.lock=threading.RLock()
        self.limit=None if limit is None else round(limit*1e7)
        self.actual=0;self.upper=0;self.outstanding={};self.ambiguous={}
        self.signal=threading.Condition(self.lock)
        self.start=time.monotonic()
    def check(self):
        if self.limit is None:return
        if self.upper+sum(self.outstanding.values())+sum(self.ambiguous.values())>self.limit:
            raise Limit('Token reservation would exceed the run budget')
    def stats(self):
        with self.lock:
            inc=sum(self.ambiguous.values())
            return dict(standard_usd=round(self.actual/1e7,7),ceiling_usd=round((self.upper+inc)/1e7,7),
                unresolved_usd=round(inc/1e7,7),reserved_usd=round(sum(self.outstanding.values())/1e7,7),
                cap_usd=None if self.limit is None else round(self.limit/1e7,7))
    def save(self):
        dump(self.job.root/'billing.json',dict(**self.stats(),active=self.outstanding,ambiguous=self.ambiguous,
             rates_per_million=dict(input=8,write=10,read=.4,output=40),units='Reservations in tenths of a microdollar'))
    REVIEW_MIN={'visual_critique':1920,'visual_final':2400,'isaac_review':1024}
    def protected(self,label):
        if self.limit is None:return 0
        if label in ('isaac_review','pair_review'):return 0
        if self.limit<19000000:
            # A runway for subsequent stages, in addition to the worst-case
            # current request. Every future request still has to reserve in full.
            if label=='visual_final':return min(1000000,self.limit//12)
            if label=='visual_critique':return min(2200000,self.limit//5)
            return self.limit//4
        if getattr(self.job,'accelerated',False):
            # Plan for three successive reviews, without double-counting the
            # current request. These are scheduling estimates. Each request
            # still reserves its own full byte bound and completion limit.
            if label=='visual_final':return min(1950000,self.limit//10)
            if label=='visual_critique':return min(4700000,self.limit//4)
            if label.startswith('edit_'):return min(5700000,self.limit//4)
            return min(7900000,self.limit//4)
        if label=='visual_final':return min(4800000,self.limit//10)
        return min(13000000,self.limit*13//44)
    def fits_review(self,label,n_input):
        if self.limit is None or label not in self.REVIEW_MIN:return True
        with self.lock:
            booked=self.upper+sum(self.outstanding.values())+sum(self.ambiguous.values())
            return booked+100*n_input+self.protected(label)+400*self.REVIEW_MIN[label]<=self.limit
    def fit_review(self,label,n_input,wanted):
        """Choose a useful output cap before serial review, or let reserve
        reject it. Never shorten a request already sent or an audit result."""
        if self.limit is None:return wanted
        floor=self.REVIEW_MIN.get(label)
        if floor is None:
            if not label.startswith('edit_') or not getattr(self.job,'accelerated',False):return wanted
            # Pending requests will settle before book() can release this one.
            floor=min(wanted,1450 if wanted<=2500 else 2070)
            with self.lock:
                spare=(self.limit-self.upper-sum(self.ambiguous.values())-self.protected(label)-100*n_input)//400
                return min(wanted,max(floor,spare))
        with self.lock:
            balance=self.limit-self.upper-sum(self.outstanding.values())-sum(self.ambiguous.values())
            spare=(balance-self.protected(label)-100*n_input)//400
            return min(wanted,max(floor,spare))
    def reserve(self,ref,label,n_input,n_output):
        with self.lock:
            require(n_input<=272000 and 0<n_output<48000,'budgeted context exceeded')
            hold=100*n_input+400*n_output
            reserve=self.protected(label)
            if self.limit is not None and hold+reserve+self.upper+sum(self.ambiguous.values())+sum(self.outstanding.values())>self.limit:
                raise Limit('Cannot reserve '+label+' while protecting final review')
            self.outstanding[ref]=hold
            self.save()
            return round(hold/1e7,7)
    def book(self,ref,label,n_input,n_output):
        # Wait for existing reservations to settle, but never issue a request
        # relying on an optimistic future discount or degraded acceptance.
        with self.signal:
            while True:
                try:return self.reserve(ref,label,n_input,n_output)
                except Limit:
                    due=self.upper+sum(self.ambiguous.values())+100*n_input+400*n_output+self.protected(label)
                    if self.limit is None or not self.outstanding or due>self.limit:raise
                    self.signal.wait(timeout=5.)
    def unsent(self,ref):
        with self.lock:
            self.outstanding.pop(ref)
            self.save();self.signal.notify_all()
    def lost(self,ref):
        with self.lock:
            self.ambiguous[ref]=self.outstanding.pop(ref)
            self.save();self.signal.notify_all()
    def settle(self,ref,row):
        with self.lock:
            limit=self.outstanding.pop(ref)
            self.actual+=round(row['standard_usd']*1e7)
            self.upper+=round(row['ceiling_usd']*1e7)
            self.save();self.signal.notify_all();self.check()
            require(round(row['ceiling_usd']*1e7)<=limit,'unexpectedly high token count')
