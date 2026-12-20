from django.test import TestCase

from at_ontology.apps.ontology.models import Ontology


class OntologyUserIdTest(TestCase):
    def test_user_id_field_is_nullable_without_fk(self):
        field = Ontology._meta.get_field("user_id")
        assert field.null is True
        assert field.is_relation is False
        assert field.db_index is True
