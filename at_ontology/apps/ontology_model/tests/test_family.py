from django.test import TestCase

from at_ontology.apps.ontology.models import Ontology
from at_ontology.apps.ontology_model.family import find_data_type_in_family
from at_ontology.apps.ontology_model.family import find_relationship_type_in_family
from at_ontology.apps.ontology_model.family import find_vertex_type_in_family
from at_ontology.apps.ontology_model.family import get_family_relationship_type_names
from at_ontology.apps.ontology_model.family import get_family_vertex_type_names
from at_ontology.apps.ontology_model.family import model_family_ids
from at_ontology.apps.ontology_model.family import model_family_ordered_ids
from at_ontology.apps.ontology_model.family import model_importer_family_ids
from at_ontology.apps.ontology_model.family import ontology_model_ids
from at_ontology.apps.ontology_model.models import DataType
from at_ontology.apps.ontology_model.models import OntologyModel
from at_ontology.apps.ontology_model.models import RelationshipType
from at_ontology.apps.ontology_model.models import VertexType


class ModelFamilyHelpersTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.root = OntologyModel.objects.create(name="family-root")
        cls.middle = OntologyModel.objects.create(name="family-middle")
        cls.child = OntologyModel.objects.create(name="family-child")
        cls.other = OntologyModel.objects.create(name="family-other")
        cls.middle.imports.add(cls.root)
        cls.child.imports.add(cls.middle)

        cls.root_shared = VertexType.objects.create(
            ontology_model=cls.root, name="Shared"
        )
        cls.root_only = VertexType.objects.create(
            ontology_model=cls.root, name="RootOnly"
        )
        cls.middle_type = VertexType.objects.create(
            ontology_model=cls.middle, name="MiddleType"
        )
        cls.child_shared = VertexType.objects.create(
            ontology_model=cls.child, name="Shared"
        )
        cls.child_only = VertexType.objects.create(
            ontology_model=cls.child, name="ChildOnly"
        )
        cls.other_shared = VertexType.objects.create(
            ontology_model=cls.other, name="Shared"
        )

        cls.root_relation = RelationshipType.objects.create(
            ontology_model=cls.root, name="RelShared"
        )
        cls.middle_relation = RelationshipType.objects.create(
            ontology_model=cls.middle, name="RelMiddle"
        )
        cls.child_relation = RelationshipType.objects.create(
            ontology_model=cls.child, name="RelShared"
        )
        cls.other_relation = RelationshipType.objects.create(
            ontology_model=cls.other, name="RelOther"
        )

        cls.root_data = DataType.objects.create(ontology_model=cls.root, name="Text")
        cls.middle_data = DataType.objects.create(
            ontology_model=cls.middle, name="Number"
        )
        cls.child_data = DataType.objects.create(
            ontology_model=cls.child, name="Text"
        )
        cls.other_data = DataType.objects.create(
            ontology_model=cls.other, name="Other"
        )

        cls.ontology = Ontology.objects.create(name="family-ontology")
        cls.ontology.imports.add(cls.child)

        cls.cycle_a = OntologyModel.objects.create(name="family-cycle-a")
        cls.cycle_b = OntologyModel.objects.create(name="family-cycle-b")
        cls.cycle_a.imports.add(cls.cycle_b)
        cls.cycle_b.imports.add(cls.cycle_a)

    async def test_model_family_ids_and_order(self):
        family = await model_family_ids(self.child.id)
        assert family == {self.child.id, self.middle.id, self.root.id}
        ordered = await model_family_ordered_ids(self.child.id)
        assert ordered == [self.child.id, self.middle.id, self.root.id]

    async def test_ontology_model_ids_union_of_import_families(self):
        ids = await ontology_model_ids(self.ontology.id)
        assert ids == {self.child.id, self.middle.id, self.root.id}
        assert await ontology_model_ids(self.other.id) == set()

    async def test_model_importer_family_ids(self):
        importers = await model_importer_family_ids(self.root.id)
        assert importers == {self.root.id, self.middle.id, self.child.id}
        assert self.other.id not in importers
        assert await model_importer_family_ids(self.middle.id) == {
            self.middle.id,
            self.child.id,
        }

    async def test_find_types_prefers_own_model_then_nearest_import(self):
        found = await find_vertex_type_in_family(self.child.id, "Shared")
        assert found is not None and found.id == self.child_shared.id
        found = await find_vertex_type_in_family(self.child.id, "MiddleType")
        assert found is not None and found.id == self.middle_type.id
        found = await find_vertex_type_in_family(self.child.id, "RootOnly")
        assert found is not None and found.id == self.root_only.id
        assert await find_vertex_type_in_family(self.child.id, "Other") is None

        found_rel = await find_relationship_type_in_family(self.child.id, "RelShared")
        assert found_rel is not None and found_rel.id == self.child_relation.id
        found_rel = await find_relationship_type_in_family(self.child.id, "RelMiddle")
        assert found_rel is not None and found_rel.id == self.middle_relation.id
        assert (
            await find_relationship_type_in_family(self.child.id, "RelOther") is None
        )

        found_data = await find_data_type_in_family(self.child.id, "Text")
        assert found_data is not None and found_data.id == self.child_data.id
        found_data = await find_data_type_in_family(self.child.id, "Number")
        assert found_data is not None and found_data.id == self.middle_data.id
        assert await find_data_type_in_family(self.child.id, "Other") is None

    async def test_family_names_are_sorted_unique_and_cycle_safe(self):
        vertex_names = await get_family_vertex_type_names(self.child.id)
        assert vertex_names == ["ChildOnly", "MiddleType", "RootOnly", "Shared"]
        assert await get_family_relationship_type_names(self.child.id) == [
            "RelMiddle",
            "RelShared",
        ]
        cycle_family = await model_family_ids(self.cycle_a.id)
        assert cycle_family == {self.cycle_a.id, self.cycle_b.id}
