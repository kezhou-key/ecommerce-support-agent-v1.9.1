"""Activity and document filters must enforce the same scope as local ranking."""
import unittest
from qdrant_client import QdrantClient, models
from qdrant_rules import intent_filter, scope_matches


class CampaignFilterTests(unittest.TestCase):
    def setUp(self):
        self.client=QdrantClient(":memory:")
        self.client.create_collection("scope",vectors_config=models.VectorParams(size=2,distance=models.Distance.COSINE))
        self.payloads=[
            dict(document_id="platform",intent_modules=["promo_1111"]),
            dict(document_id="platform",intent_modules=["return_consult"],activity_id=None),
            dict(document_id="platform",intent_modules=["promo_1111"],activity_id="double11_2026"),
            dict(document_id="double12",intent_modules=["promo_1111"],activity_id="double12_2026"),
            dict(document_id="double12",intent_modules=["return_consult"],activity_id="double12_2026"),
        ]
        self.client.upsert("scope",points=[models.PointStruct(id=i,vector=[1.0,0.0],payload=p) for i,p in enumerate(self.payloads)])

    def tearDown(self):
        self.client.close()

    def ids(self,**kwargs):
        points,_=self.client.scroll("scope",scroll_filter=intent_filter(**kwargs),with_payload=True,limit=20)
        return {p.id for p in points}

    def test_legacy_no_scope_keeps_all_points(self):
        self.assertEqual(self.ids(),set(range(5)))

    def test_explicit_campaign_excludes_other_and_general(self):
        self.assertEqual(self.ids(activity_id="double12_2026"),{3,4})
        self.assertEqual(self.ids(activity_id="double11_2026"),{2})

    def test_campaign_plus_general_never_admits_other_campaign(self):
        self.assertEqual(self.ids(activity_id="double12_2026",allow_general=True),{0,1,3,4})
        self.assertEqual(self.ids(activity_id="double11_2026",allow_general=True),{0,1,2})

    def test_general_matches_missing_and_explicit_null(self):
        self.assertEqual(self.ids(activity_id="__general__"),{0,1})

    def test_document_and_intent_are_hard_filters(self):
        self.assertEqual(self.ids(activity_id="double12_2026",allow_general=True,document_id="platform"),{0,1})
        self.assertEqual(self.ids(activity_id="double12_2026",allow_general=True,intent="promo_1111"),{0,3})
        self.assertEqual(self.ids(activity_id="double12_2026",document_id="platform"),set())

    def test_local_and_qdrant_scope_match(self):
        for campaign in [None,"double11_2026","double12_2026","__general__"]:
            for allow_general in [False,True]:
                for document in [None,"platform","double12"]:
                    expected={i for i,p in enumerate(self.payloads) if scope_matches(p,campaign,allow_general,document)}
                    self.assertEqual(self.ids(activity_id=campaign,allow_general=allow_general,document_id=document),expected)


if __name__=="__main__":
    unittest.main()

