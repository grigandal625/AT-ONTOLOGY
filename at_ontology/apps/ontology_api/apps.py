from django.apps import AppConfig


class OntologyApiConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "at_ontology.apps.ontology_api"
    label = "ontology_api"
    verbose_name = "AT Ontology API"
