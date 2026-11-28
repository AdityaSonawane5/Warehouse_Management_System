from django.contrib import admin

from warehouse.models import (
    DailyOccupancySnapshot,
    MovementEvent,
    Pallet,
    Shuttle,
    User,
    WarehouseLocation,
)

admin.site.register(User)
admin.site.register(WarehouseLocation)
admin.site.register(Pallet)
admin.site.register(Shuttle)
admin.site.register(DailyOccupancySnapshot)
admin.site.register(MovementEvent)
