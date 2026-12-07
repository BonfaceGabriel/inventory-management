from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings
from rest_framework.test import APIRequestFactory, force_authenticate

from payments.auth import InventoryAPIUser
from payments.inventory_api_views import inventory_products_list
from payments.services import inventory_aggregation_service as svc


def product(code):
    return {
        'prod_code': code,
        'prod_name': code,
        'category_name': 'Demo',
        'description': None,
        'image_url': None,
        'image': None,
        'stock': [],
    }


@override_settings(
    BRANCH_ID='branch-a',
    BRANCH_NAME='Renamed Branch A',
    PAYMENT_RELAY_TARGETS=[{
        'id': 'branch-b',
        'name': 'Renamed Branch B',
        'url': 'https://branch.example',
    }],
    VITE_INVENTORY_API_KEY='test-key',
)
class InventoryCatalogueBranchesTest(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_inventory_ids_survive_display_name_changes(self):
        self.assertEqual(svc.get_branches(use_cache=False), [
            {'id': 'branch-a', 'name': 'Renamed Branch A'},
            {'id': 'branch-b', 'name': 'Renamed Branch B'},
        ])
        with self.settings(BRANCH_NAME='Another Display Name'):
            self.assertEqual(svc.get_local_branch_info()['id'], 'branch-a')

    @patch.object(svc.requests, 'get')
    def test_remote_stock_uses_the_registry_id(self, get):
        get.return_value.json.return_value = {
            'products': [{
                'code': 'DEMO',
                'name': 'Demo',
                'stock': [{
                    'branchId': 'old-id',
                    'branchName': 'Old name',
                    'quantity': 3,
                    'inStock': True,
                }],
            }],
        }
        records = svc._fetch_branch_products(
            'https://branch.example', {'id': 'branch-b', 'name': 'Branch B'}, 'test-key'
        )
        self.assertEqual(records[0]['stock'][0]['branch_id'], 'branch-b')
        self.assertEqual(records[0]['stock'][0]['quantity'], 3)

    @patch.object(svc, '_fetch_branch_products')
    @patch.object(svc, 'get_local_products', return_value=[product('LOCAL')])
    def test_partial_catalogue_reports_outage_and_keeps_last_known_product_metadata(self, local, remote):
        remote_only = product('REMOTE')
        remote_only['stock'] = [{
            'branch_id': 'branch-b', 'branch_name': 'Renamed Branch B',
            'quantity': 3, 'in_stock': True,
        }]
        remote.side_effect = [[remote_only], None, []]
        svc.get_inventory_snapshot(use_cache=False)
        snapshot = svc.get_inventory_snapshot(use_cache=False)
        self.assertEqual(snapshot['unconfirmed_branches'], [{'id': 'branch-b', 'name': 'Renamed Branch B'}])
        self.assertEqual([p['prod_code'] for p in snapshot['products']], ['LOCAL'])
        self.assertEqual(snapshot['catalogue_products'][1], product('REMOTE'))

        recovered = svc.get_inventory_snapshot(use_cache=False)
        self.assertEqual(recovered['unconfirmed_branches'], [])
        self.assertEqual([p['prod_code'] for p in recovered['catalogue_products']], ['LOCAL'])

    @patch.object(svc, 'get_inventory_snapshot')
    def test_branch_health_response_is_opt_in(self, snapshot):
        snapshot.return_value = {
            'products': [product('LOCAL')],
            'catalogue_products': [product('LOCAL'), product('LAST-KNOWN')],
            'unconfirmed_branches': [{'id': 'branch-b', 'name': 'Branch B'}],
        }
        factory = APIRequestFactory()
        request = factory.get('/products/')
        force_authenticate(request, user=InventoryAPIUser())
        self.assertEqual([p['code'] for p in inventory_products_list(request).data], ['LOCAL'])

        request = factory.get('/products/', {'include_branch_health': 'true'})
        force_authenticate(request, user=InventoryAPIUser())
        response = inventory_products_list(request).data
        self.assertEqual([p['code'] for p in response['results']], ['LOCAL', 'LAST-KNOWN'])
        self.assertEqual(response['unconfirmedBranches'], [{'id': 'branch-b', 'name': 'Branch B'}])
