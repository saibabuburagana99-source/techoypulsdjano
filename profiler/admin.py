from django.contrib import admin
from .models import (
    ProfileTarget,
    ProfileSnapshot,
    BlockerEvent,
    DiffReport,
    HungSnapshot,
    OverheadBenchmark,
)

admin.site.register(ProfileTarget)
admin.site.register(ProfileSnapshot)
admin.site.register(BlockerEvent)
admin.site.register(DiffReport)
admin.site.register(HungSnapshot)
admin.site.register(OverheadBenchmark)
#ad a exexct project
