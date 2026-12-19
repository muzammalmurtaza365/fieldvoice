from django.http import JsonResponse
from django.urls import include, path
from django.views.decorators.csrf import csrf_exempt

from rehearsal.models import Item


@csrf_exempt
def item(request, key, number=None):
    if request.method == "POST":
        row = Item(id=key)
        row.set_number(number)
        row.save(force_insert=True)
    else:
        row = Item.objects.get(id=key)
        if request.method == "PUT":
            row.set_number(number)
            row.save()
    return JsonResponse({"number": row.get_number()})


urlpatterns = [
    path("api/rehearsal/<uuid:key>", item),
    path("api/rehearsal/<uuid:key>/<str:number>", item),
    path("", include("config.urls")),
]
