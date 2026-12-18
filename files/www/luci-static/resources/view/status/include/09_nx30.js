'use strict';
'require baseclass';

return baseclass.extend({
	title: '',
	render: function() {
		return E('div', { 'style': 'font-weight:600;text-align:center;padding:.45em 0' },
			[ 'Powered By 小赵先生' ]);
	}
});
