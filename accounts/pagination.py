"""Bounded email keyset navigation for the customer subset."""
from django.contrib.admin.views.main import ChangeList, IncorrectLookupParameters
from django.core import signing


class CustomerChangeList(ChangeList):
    def get_query_string(self, new_params=None, remove=None):
        remove = list(remove or [])
        if 'cursor' not in (new_params or {}):
            remove.append('cursor')
        return super().get_query_string(new_params, remove)

    def get_filters_params(self, params=None):
        params = super().get_filters_params(params)
        params.pop('cursor', None)
        return params

    def get_results(self, request):
        queryset = self.queryset.order_by('email')
        cursor = request.GET.get('cursor')
        direction = 'next'
        if cursor:
            try:
                direction, email = signing.loads(cursor, salt='customer-page')
                if direction not in ('next', 'previous') or not isinstance(email, str):
                    raise ValueError
            except (signing.BadSignature, ValueError, TypeError):
                raise IncorrectLookupParameters
            queryset = queryset.filter(**{
                'email__gt' if direction == 'next' else 'email__lt': email,
            })
        if direction == 'previous':
            queryset = queryset.order_by('-email')
        rows = list(queryset[:self.list_per_page + 1])
        extra = len(rows) > self.list_per_page
        rows = rows[:self.list_per_page]
        if direction == 'previous':
            rows.reverse()
        self.previous_url = self.next_url = None
        has_previous = extra if direction == 'previous' else bool(cursor)
        has_next = bool(cursor) if direction == 'previous' else extra
        if rows:
            if has_previous:
                self.previous_url = self.get_query_string({'cursor': signing.dumps(
                    ['previous', rows[0].email], salt='customer-page')}, remove=['p', 'all'])
            if has_next:
                self.next_url = self.get_query_string({'cursor': signing.dumps(
                    ['next', rows[-1].email], salt='customer-page')}, remove=['p', 'all'])
        self.result_list = rows
        self.result_count = len(rows)
        self.full_result_count = None
        self.show_full_result_count = False
        self.show_admin_actions = False
        self.can_show_all = False
        self.multi_page = bool(self.previous_url or self.next_url)
        self.paginator = None
