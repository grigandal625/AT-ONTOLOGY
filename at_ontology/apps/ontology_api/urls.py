from adrf.routers import DefaultRouter
from django.urls import include
from django.urls import path

from at_ontology.apps.ontology_api.views import ConstraintViewSet
from at_ontology.apps.ontology_api.views import DataTypeViewSet
from at_ontology.apps.ontology_api.views import RelationshipArtifactViewSet
from at_ontology.apps.ontology_api.views import RelationshipPropertyViewSet
from at_ontology.apps.ontology_api.views import RelationshipViewSet
from at_ontology.apps.ontology_api.views import MeView
from at_ontology.apps.ontology_api.views import OntologyModelViewSet
from at_ontology.apps.ontology_api.views import OntologyViewSet
from at_ontology.apps.ontology_api.views import RelationshipTypeArtifactViewSet
from at_ontology.apps.ontology_api.views import RelationshipTypePropertyViewSet
from at_ontology.apps.ontology_api.views import RelationshipTypeViewSet
from at_ontology.apps.ontology_api.views import VertexTypeArtifactViewSet
from at_ontology.apps.ontology_api.views import VertexTypePropertyViewSet
from at_ontology.apps.ontology_api.views import VertexArtifactViewSet
from at_ontology.apps.ontology_api.views import VertexPropertyViewSet
from at_ontology.apps.ontology_api.views import VertexTypeViewSet
from at_ontology.apps.ontology_api.views import VertexViewSet

router = DefaultRouter()
router.register(r"ontology-models", OntologyModelViewSet, basename="ontology-models")
router.register(r"ontologies", OntologyViewSet, basename="ontologies")
router.register(r"vertices", VertexViewSet, basename="vertices")
router.register(r"relationships", RelationshipViewSet, basename="relationships")
router.register(r"vertex-properties", VertexPropertyViewSet, basename="vertex-properties")
router.register(r"vertex-artifacts", VertexArtifactViewSet, basename="vertex-artifacts")
router.register(
    r"relationship-properties", RelationshipPropertyViewSet, basename="relationship-properties"
)
router.register(
    r"relationship-artifacts", RelationshipArtifactViewSet, basename="relationship-artifacts"
)
router.register(r"data-types", DataTypeViewSet, basename="data-types")
router.register(r"constraints", ConstraintViewSet, basename="constraints")
router.register(r"vertex-types", VertexTypeViewSet, basename="vertex-types")
router.register(r"relationship-types", RelationshipTypeViewSet, basename="relationship-types")
router.register(
    r"vertex-type-properties", VertexTypePropertyViewSet, basename="vertex-type-properties"
)
router.register(
    r"relationship-type-properties",
    RelationshipTypePropertyViewSet,
    basename="relationship-type-properties",
)
router.register(
    r"vertex-type-artifacts", VertexTypeArtifactViewSet, basename="vertex-type-artifacts"
)
router.register(
    r"relationship-type-artifacts",
    RelationshipTypeArtifactViewSet,
    basename="relationship-type-artifacts",
)

urlpatterns = [
    path("", include(router.urls)),
    path("me/", MeView.as_view()),
]
