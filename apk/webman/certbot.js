/* Copyright (c) 2026 Cappysan. All rights reserved. */

Ext.define('AS.ARC.apps.certbot.core', {
    extend: 'Ext.util.Observable',

    apiUrl: AS.ARC.util.getUserAppsPath() + 'cappysan-certbot/' + 'certbot.cgi',

    constructor: function (config) {
        Ext.apply(this, config);
        this.callParent();
        this.init(config);
    },

    init: function () {
        var fn = this;

        fn.win = fn.desktop.createWindow({
            app:       fn.app,
            id:        fn.id,
            itemId:    fn.id,
            title:     '<div class="as-header" style="background-image:url(' + AS.ARC.util.fixDc('/apps/cappysan-certbot/images/icon-app-task.png') + ');background-position:50%;background-repeat:no-repeat;"></div><div class="as-header-text">Certbot</div>',

            width:     700,
            height:    500,
            minWidth:  700,
            minHeight: 500,
            resizable: true,
            border:    false,
            layout:    'fit',
            items:     [fn.getMainPanel()],
            listeners: {
                afterrender: function (win) {
                    win.header.items.items[1].hide();
                    fn.loadTabs(0);
                },
                // Unsaved settings: ask before closing, cf: confirmLeave
                beforeclose: function (win) {
                    if (fn._closeConfirmed) { return true; }
                    if (!fn.settingsPageChanged()) { return true; }
                    fn.confirmLeave(function () { fn._closeConfirmed = true; win.close(); });
                    return false;
                },
                close: function () {
                    if (fn.credWin && !fn.credWin.isDestroyed) { fn.credWin.destroy(); }
                }
            }
        });
    },

    // Horizontal tabs: General (certificate), Settings
    loadTabs: function (active) {
        var fn        = this,
            cardPanel = fn.win.down('#cardPanel'),
            results   = {},
            tabs      = ['certificate', 'settings'];

        fn.win.el.mask(_S('COMMON', 'LOADING'));

        var render = function () {
            fn.win.el.unmask();
            cardPanel.removeAll();
            var tabPanel = cardPanel.add(Ext.create('Ext.tab.Panel', {
                itemId:         'tabPanel',
                cls:            'as-tab-panel',
                border:         false,
                minButtonWidth: 90,
                items:          [],
                listeners: {
                    // Unsaved settings: ask before leaving the Settings tab
                    beforetabchange: function (panel, newTab) {
                        if (fn._confirmed) { fn._confirmed = false; return true; }
                        if (!fn.settingsPageChanged()) { return true; }
                        fn.confirmLeave(function () { fn._confirmed = true; panel.setActiveTab(newTab); });
                        return false;
                    }
                }
            }));
            fn.renderCertificateTab(tabPanel, results.certificate);
            fn.renderSettingsTab(tabPanel, results.settings);
            tabPanel.setActiveTab(active || 0);
            if (fn._pendingTip) {
                var tip = fn._pendingTip;
                fn._pendingTip = null;
                Ext.defer(function () { fn.showStatusTip(tip); }, 100);
            }
        };

        var load = function (i) {
            if (i === tabs.length) { render(); return; }
            AS.ARC.ajax({
                url:    AS.ARC.util.getApiUrlWithSid(fn.apiUrl, { act: 'get', tab: tabs[i] }),
                method: 'post',
                success: function (json) { results[tabs[i]] = json; load(i + 1); },
                failure: function (json) {
                    fn.win.el.unmask();
                    AS.ARC.util.showMsgWindow({ 5000: _S('COMMON', 'SESSION_TIMEOUT') }, json, fn.win);
                }
            });
        };
        load(0);
    },

    /* ── Certificate tab ────────────────────────────────────────────────── */
    renderCertificateTab: function (cardPanel, json) {
        var fn         = this,
            labelWidth = 100;

        // Compute expiry note
        var expiryNote = '';
        if (json.not_after) {
            var expDate = new Date(json.not_after);
            var now     = new Date();
            var diffMs  = expDate - now;
            if (!isNaN(diffMs)) {
                if (diffMs <= 0) {
                    expiryNote = 'Certificate is expired.';
                } else {
                    var days = Math.floor(diffMs / 86400000);
                    expiryNote = 'Expires in ' + days + ' day' + (days !== 1 ? 's' : '');
                }
            }
        }

        var field = function (label, value) {
            return {
                xtype:      'textfield',
                fieldLabel: AS.ARC.util.fontToBold(label),
                labelWidth: labelWidth,
                readOnly:   true,
                cls:        'certbot-readonly',
                value:      value || ''
            };
        };

        var items = [
            field('Issuer',      json.issuer),
            field('CN',          json.cn),
            field('Not Before',  json.not_before),
            field('Not After',   json.not_after),
            field('Serial',      json.serial),
            field('Identifiers', json.identifiers)
        ];

        if (expiryNote) {
            items.push({
                xtype: 'displayfield',
                value: expiryNote
            });
        }

        items.push({
            xtype: 'displayfield',
            value: '<a href="#" onclick="AS.ARC.core.openApp(\'app-settings\', \'certificate\'); return false;">' + _S('CERTBOT', 'LINK_CERTIFICATE_MANAGER') + '</a>'
        });

        cardPanel.add(Ext.create('Ext.panel.Panel', {
            title:      _S('CERTBOT', 'TAB_GENERAL'),
            cls:        'as-page-panel app-cappysan-certbot',
            border:     false,
            layout:     'anchor',
            autoScroll: true,
            defaults:   { anchor: '100%' },
            // Same spacing as before, without the title and its line
            items: [{
                xtype:    'fieldset',
                border:   false,
                defaults: { anchor: '100%', msgTarget: AS.ARC.config.msgTarget },
                items:    items
            }]
        }));
    },

    /* ── OVH API token ──────────────────────────────────────────────────── */
    // Build the OVH createToken URL with the rights certbot needs for the
    // DNS zones of the configured domains. The zones are computed by the CGI
    // from the public suffix list (eg: *.ivy.example.co.uk -> example.co.uk).
    //
    // For subdomains (eg: ivy.example.com), certbot first looks for a zone
    // named after the subdomain with GET /domain/zone/<subdomain>/status.
    // That call must be allowed so that OVH answers 404, not 403, and certbot
    // moves on to the parent zone.
    ovhTokenHosts: {
        'ovh-eu': 'https://auth.eu.ovhcloud.com',
        'ovh-ca': 'https://auth.ca.ovhcloud.com',
        'ovh-us': 'https://auth.us.ovhcloud.com'
    },

    ovhTokenUrl: function (zones, subdomains, endpoint) {
        var rules = [['GET', '/domain/zone/']],
            host  = this.ovhTokenHosts[endpoint] || this.ovhTokenHosts['ovh-eu'];

        Ext.Array.each(subdomains || [], function (sub) {
            rules.push(['GET', '/domain/zone/' + sub + '/status']);
        });

        Ext.Array.each(zones || [], function (zone) {
            var base = '/domain/zone/' + zone;
            rules.push(
                ['GET',    base + '/status'],
                ['GET',    base + '/record'],
                ['GET',    base + '/record/*'],
                ['POST',   base + '/record'],
                ['POST',   base + '/refresh'],
                ['DELETE', base + '/record/*']
            );
        });

        return host + '/api/createToken?' + Ext.Array.map(rules, function (rule) {
            return rule[0] + '=' + encodeURIComponent(rule[1]);
        }).join('&');
    },

    ovhTokenLink: function (zones, subdomains, endpoint) {
        return '<a href="' + Ext.String.htmlEncode(this.ovhTokenUrl(zones, subdomains, endpoint)) + '" target="_blank">Create OVH API token</a>';
    },

    // Rebuild the link from the last known zones and the selected endpoint
    refreshOvhTokenLink: function () {
        var fn       = this,
            w        = (fn.credWin && !fn.credWin.isDestroyed) ? fn.credWin : null,
            link     = w ? w.down('#ovhTokenLink') : null,
            endpoint = w ? w.down('#ovhEndpoint') : null;
        if (link) { link.setValue(fn.ovhTokenLink(fn.ovhZones || [], fn.ovhSubdomains || [], endpoint ? endpoint.getValue() : 'ovh-eu')); }
    },

    // A bare "*" is not a valid domain
    hasBareWildcard: function (domainsValue) {
        return Ext.Array.some(String(domainsValue || '').split(/[\s,]+/), function (domain) {
            return /^\*\.?$/.test(domain);
        });
    },

    // Zones computed in the browser, used until the CGI answers (or if it
    // fails). Assumes a single-label public suffix (eg: example.com).
    localOvhZones: function (domainsValue) {
        var zones = [], subdomains = [];

        Ext.Array.each(String(domainsValue || '').split(/[\s,]+/), function (domain) {
            var labels = domain.toLowerCase().replace(/^\*\./, '').replace(/\.$/, '').split('.'),
                zone, i, sub;
            if (labels.length < 2 || !/^[a-z0-9.-]+$/.test(labels.join('.'))) { return; }
            zone = labels.slice(-2).join('.');
            Ext.Array.include(zones, zone);
            for (i = 0; i < labels.length - 2; i++) {
                sub = labels.slice(i).join('.');
                Ext.Array.include(subdomains, sub);
            }
        });
        return { zones: zones, subdomains: subdomains };
    },

    updateOvhTokenLink: function (domainsValue) {
        var fn    = this,
            local = fn.localOvhZones(domainsValue);

        // Update the link right away from the field value
        fn.ovhDomainsValue = domainsValue || '';
        fn.ovhZones        = local.zones;
        fn.ovhSubdomains   = local.subdomains;
        fn.refreshOvhTokenLink();

        // Then refine it with the public suffix list
        clearTimeout(fn.ovhTokenTimer);
        fn.ovhTokenTimer = setTimeout(function () {
            if (!fn.credWin || fn.credWin.isDestroyed || fn.hasBareWildcard(domainsValue)) { return; }

            AS.ARC.ajax({
                url:    AS.ARC.util.getApiUrlWithSid(fn.apiUrl, { act: 'zones' }),
                method: 'post',
                params: { domains: domainsValue || '' },
                success: function (json) {
                    // Ignore answers for a previous value of the field
                    if ((domainsValue || '') !== fn.ovhDomainsValue || !json || !json.zones) { return; }
                    fn.ovhZones      = json.zones;
                    fn.ovhSubdomains = json.subdomains || [];
                    fn.refreshOvhTokenLink();
                },
                failure: function () {}
            });
        }, 500);
    },

    /* ── Settings tab ───────────────────────────────────────────────────── */
    renderSettingsTab: function (cardPanel, json) {
        var fn         = this,
            labelWidth = 140;

        fn._settingsJson = json;

        // Credentials, edited in the popup of the provider
        fn._provider     = json.provider || '';
        fn._credsChanged = false;
        fn._creds    = {
            endpoint:        json.endpoint || '',
            application_key: json.application_key || '',
            consumer_key:    json.consumer_key || '',
            secretSet:       !!json.application_secret_set
        };

        var advancedItems = [{
            xtype:      'textfield',
            fieldLabel: AS.ARC.util.fontToBold(_S('CERTBOT', 'LABEL_CMDLINE')),
            labelWidth: labelWidth,
            itemId:     'settingsCmdline',
            value:      json.cmdline || '',
            anchor:     '100%'
        }];

        if (json.token) {
            advancedItems.push({
                xtype: 'displayfield',
                value: '<a href="/portal/downloads/' + json.token + '-certificates.zip" target="_blank">Download certificate</a>'
            });
        }

        advancedItems.push({
            xtype: 'displayfield',
            value: '<a href="#" onclick="AS.ARC.core.openApp(\'app-systemInformation\', \'log\'); return false;">View certbot logs</a>'
        });

        cardPanel.add(Ext.create('Ext.panel.Panel', {
            title:      _S('CERTBOT', 'TAB_SETTINGS'),
            cls:        'as-page-panel app-cappysan-certbot',
            border:     false,
            layout:     'anchor',
            autoScroll: true,
            defaults:   { anchor: '100%' },
            items: [{
                xtype:    'fieldset',
                title:    _S('CERTBOT', 'SECTION_SETTINGS'),
                defaults: { anchor: '100%', msgTarget: AS.ARC.config.msgTarget },
                items: [{
                    xtype:      'textfield',
                    fieldLabel: AS.ARC.util.fontToBold(_S('CERTBOT', 'LABEL_DOMAINS')),
                    labelWidth: labelWidth,
                    itemId:     'settingsDomains',
                    anchor:     '100%',
                    emptyText:  'e.g. *.example.com',
                    value:      json.domains || '',
                    validator:  function (value) {
                        return fn.hasBareWildcard(value) ? _S('CERTBOT', 'ERR_DOMAINS_WILDCARD') : true;
                    },
                    listeners:  {
                        change: function (field, value) {
                            fn.updateOvhTokenLink(value);
                            fn.updateRenewButtonState();
                        }
                    }
                }, {
                    xtype:      'combo',
                    fieldLabel: AS.ARC.util.fontToBold(_S('CERTBOT', 'LABEL_PROVIDER')),
                    labelWidth: labelWidth,
                    itemId:     'settingsProvider',
                    store:      ['ovh'],
                    editable:   false,
                    value:      json.provider || null,
                    anchor:     '100%',
                    listeners:  {
                        select: function (combo) { fn.openCredentials(combo.getValue()); }
                    }
                }, {
                    // Below the provider, aligned with the fields
                    xtype:  'container',
                    layout: 'hbox',
                    items:  [{
                        xtype: 'component',
                        width: labelWidth + 5
                    }, {
                        xtype:   'button',
                        itemId:  'btnConfigure',
                        text:    _S('CERTBOT', 'BTN_CONFIGURE'),
                        handler: function () { fn.openCredentials(fn.win.down('#settingsProvider').getValue()); }
                    }]
                }]
            }, {
                xtype:    'fieldset',
                title:    _S('CERTBOT', 'SECTION_ADVANCED'),
                defaults: { anchor: '100%', msgTarget: AS.ARC.config.msgTarget },
                items:    advancedItems
            }],
            dockedItems: [{
                xtype: 'toolbar',
                dock:  'bottom',
                ui:    'footer',
                items: [
                    { xtype: 'displayfield', itemId: 'statusTip', width: 350, hidden: true, value: '' },
                    { xtype: 'component', flex: 1 },
                    {
                        xtype:   'button',
                        itemId:  'btnRenew',
                        text:    _S('CERTBOT', 'BTN_RENEW'),
                        cls:     'certbot-btn-white',
                        handler: function () { fn.renewCertificate(); }
                    },
                    {
                        xtype:   'button',
                        text:    _S('COMMON', 'APPLY'),
                        handler: function () { fn.saveSettingsTab(); }
                    }
                ]
            }]
        }));

        fn.updateRenewButtonState();
    },

    /* ── Credentials popup ──────────────────────────────────────────────── */
    // Opened when a provider is selected. The values are saved with Apply.
    openCredentials: function (provider) {
        var fn         = this,
            labelWidth = 130,
            fieldWidth = 420,
            creds      = fn._creds;

        if (provider !== 'ovh') { return; }
        if (fn.credWin && !fn.credWin.isDestroyed) { fn.credWin.close(); }

        // Same popup as the ADM applications
        fn.credWin = Ext.create('AS.ARC.msgWindow', {
            parentWin: fn.win,
            title:     _S('CERTBOT', 'SECTION_CREDENTIALS'),
            width:     560,
            height:    300,
            iconType:  'info',
            // Each field: same label and field widths
            asItems: Ext.Array.map([{
                xtype:      'combo',
                fieldLabel: AS.ARC.util.fontToBold('Endpoint'),
                itemId:     'ovhEndpoint',
                store:      ['ovh-eu', 'ovh-ca', 'ovh-us'],
                editable:   false,
                value:      creds.endpoint || 'ovh-eu',
                listeners:  {
                    change: function () { fn.refreshOvhTokenLink(); }
                }
            }, {
                xtype:  'displayfield',
                itemId: 'ovhTokenLink',
                value:  fn.ovhTokenLink([], [], creds.endpoint || 'ovh-eu')
            }, {
                xtype:      'textfield',
                fieldLabel: AS.ARC.util.fontToBold('Application Key'),
                itemId:     'ovhAppKey',
                value:      creds.application_key
            }, {
                xtype:      'textfield',
                fieldLabel: AS.ARC.util.fontToBold('Application Secret'),
                itemId:     'ovhAppSecret',
                inputType:  'password',
                value:      '',
                emptyText:  creds.secretSet ? _S('CERTBOT', 'HINT_SECRET_UNCHANGED') : ''
            }, {
                xtype:      'textfield',
                fieldLabel: AS.ARC.util.fontToBold('Consumer Key'),
                itemId:     'ovhConsumerKey',
                value:      creds.consumer_key
            }, {
                xtype:      'displayfield',
                hideLabel:  true,
                value:      _S('CERTBOT', 'WARN_KEYS_PLAINTEXT')
            }], function (item) {
                return Ext.applyIf(item, { labelWidth: labelWidth, width: fieldWidth });
            }),
            fbar: [{
                text:    _S('COMMON', 'OK'),
                handler: function () { fn.saveCredentials(provider); }
            }, {
                text:    _S('COMMON', 'CANCEL'),
                handler: function () { fn.credWin.close(); }
            }]
        });
        // Cancelled: back to the previous provider
        fn.credWin.on('close', function () {
            var combo = (fn.win && !fn.win.isDestroyed) ? fn.win.down('#settingsProvider') : null;
            if (combo && combo.getValue() !== fn._provider) { combo.setValue(fn._provider || null); }
            fn.credWin = null;
            if (combo) { fn.updateRenewButtonState(); }
        });
        fn.credWin.show();
        fn.updateOvhTokenLink(fn.win.down('#settingsDomains').getValue());
    },

    // The popup values are saved right away, as dns_<key>, with the provider
    saveCredentials: function (provider) {
        var fn     = this,
            w      = fn.credWin,
            creds  = fn._creds,
            values = {
                provider:           provider,
                endpoint:           w.down('#ovhEndpoint').getValue() || 'ovh-eu',
                application_key:    w.down('#ovhAppKey').getValue() || '',
                application_secret: w.down('#ovhAppSecret').getValue() || '',
                consumer_key:       w.down('#ovhConsumerKey').getValue() || ''
            };

        w.el.mask(_S('COMMON', 'APPLYING'));
        AS.ARC.ajax({
            url:    AS.ARC.util.getApiUrlWithSid(fn.apiUrl, { act: 'credentials' }),
            method: 'post',
            params: values,
            success: function () {
                creds.secretSet       = values.application_secret !== '' || (creds.secretSet && fn._provider === provider);
                creds.endpoint        = values.endpoint;
                creds.application_key = values.application_key;
                creds.consumer_key    = values.consumer_key;
                fn._provider     = provider;
                fn._credsChanged = true;
                if (fn._settingsJson) { fn._settingsJson.provider = provider; }
                w.close();
                fn.updateRenewButtonState();
            },
            failure: function (json) {
                if (w.el) { w.el.unmask(); }
                AS.ARC.util.showMsgWindow({ 5000: _S('COMMON', 'SESSION_TIMEOUT') }, json, fn.win);
            }
        });
    },

    settingsValues: function () {
        var fn  = this,
            get = function (id) { var c = fn.win.down('#' + id); return c ? (c.getValue() || '') : ''; };
        return {
            domains:  get('settingsDomains'),
            provider: get('settingsProvider'),
            cmdline:  get('settingsCmdline')
        };
    },

    // The credentials are saved by their popup
    settingsChanged: function (v) {
        var json = this._settingsJson || {};
        return v.domains  !== (json.domains || '') ||
               v.provider !== (json.provider || '') ||
               v.cmdline  !== (json.cmdline || '');
    },

    // Only the Settings page has settings to save
    settingsPageChanged: function () {
        var fn = this;
        if (!fn.win || fn.win.isDestroyed || !fn.win.down('#settingsDomains')) { return false; }
        return fn.settingsChanged(fn.settingsValues());
    },

    // Apply saves the settings if needed, then renews the certificate, if something changed
    saveSettingsTab: function () {
        var fn      = this,
            domains = fn.win.down('#settingsDomains'),
            values  = fn.settingsValues(),
            changed = fn.settingsChanged(values);

        if (domains && !domains.isValid()) { return; }
        // At least one change: the settings, or the credentials saved by their popup
        if (!changed && !fn._credsChanged) {
            fn.showStatusTip('unchanged');
            return;
        }
        fn.saveAndRenew(values, changed, false, 'applied');
    },

    // Force Renewal saves the settings if needed, then renews with --force-renewal
    renewCertificate: function () {
        var fn      = this,
            domains = fn.win.down('#settingsDomains'),
            values  = fn.settingsValues();

        if (domains && !domains.isValid()) { return; }
        fn.saveAndRenew(values, fn.settingsChanged(values), true, null);
    },

    saveAndRenew: function (values, changed, force, tip) {
        var fn       = this,
            btnRenew = fn.win.down('#btnRenew');

        var failure = function (json) {
            fn.win.el.unmask();
            fn.updateRenewButtonState();
            AS.ARC.util.showMsgWindow({ 5000: _S('COMMON', 'SESSION_TIMEOUT') }, json, fn.win);
        };

        var renew = function () {
            AS.ARC.ajax({
                url:     AS.ARC.util.getApiUrlWithSid(fn.apiUrl, { act: 'renew' }),
                method:  'post',
                params:  { force: force ? '1' : '0' },
                timeout: 300000,
                success: function () {
                    fn.win.el.unmask();
                    fn._pendingTip = tip;
                    fn.loadTabs(1);
                },
                failure: function (json) {
                    fn.win.el.unmask();
                    fn.loadTabs(1);
                    if (json && json.error_msg) {
                        AS.ARC.msgWindow.show({ parentWin: fn.win, title: _S('COMMON', 'WARNING'), width: 500, height: 200, iconType: 'warn', asItems: [{ xtype: 'displayfield', value: Ext.String.htmlEncode(json.error_msg) }], fbar: [{ text: _S('COMMON', 'OK'), handler: function () { this.up('window').close(); } }] });
                    } else {
                        AS.ARC.util.showMsgWindow({ 5000: _S('COMMON', 'SESSION_TIMEOUT') }, json, fn.win);
                    }
                }
            });
        };

        if (btnRenew) { btnRenew.disable(); }
        fn.win.el.mask(_S('COMMON', 'APPLYING'));
        if (!changed) { renew(); return; }
        AS.ARC.ajax({
            url:     AS.ARC.util.getApiUrlWithSid(fn.apiUrl, { act: 'set', tab: 'settings' }),
            method:  'post',
            params:  values,
            success: renew,
            failure: failure
        });
    },

    /* ── Status tip ─────────────────────────────────────────────────────── */
    // Same field, icons, texts and animation as the ADM applications, cf: AS.ARC.statusTip
    showStatusTip: function (kind) {
        var fn    = this,
            field = (fn.win && !fn.win.isDestroyed) ? fn.win.down('#statusTip') : null,
            icon, text;

        if (!field || !field.el) { return; }
        if (kind === 'unchanged') {
            icon = '<img style="margin-right:8px;" src="resources/images/icons/' + AS.ARC.util.fixDc('alert.png') + '" alt="" >';
            text = '<span>' + _S('COMMON', 'SETTING_NO_CHANGE') + '</span>';
        } else {
            icon = '<img style="margin-right:8px;" src="resources/images/icons/common_16x16/' + AS.ARC.util.fixDc('common-icon_16X16_status_tip_ok.png') + '" alt="" >';
            text = '<span>' + _S('COMMON', 'APPLY_CHANGE') + '</span>';
        }
        if (fn._tipTimer) { clearTimeout(fn._tipTimer); }
        field.hide();
        field.setValue(icon + ' ' + text);
        field.el.fadeIn({ useDisplay: true });
        field.show();
        fn._tipTimer = setTimeout(function () {
            if (field.el && !field.isDestroyed) { field.el.fadeOut({ useDisplay: false }); }
            fn._tipTimer = null;
        }, 5000);
    },

    // Same confirmation as the ADM applications, cf: AS.ARC.fnTabPanel.onDataConfirm
    confirmLeave: function (onYes) {
        var fn = this,
            popup;

        popup = Ext.create('AS.ARC.msgWindow', {
            parentWin: fn.win,
            title:     _S('COMMON', 'CONFIRMATION'),
            width:     400,
            height:    200,
            iconType:  'question',
            asItems:   [{ xtype: 'displayfield', value: _S('COMMON', 'CONFIRM_SETTING_MODIFY') }],
            fbar: [{
                text:    _S('COMMON', 'YES'),
                handler: function () { popup.close(); onYes(); }
            }, {
                text:    _S('COMMON', 'NO'),
                handler: function () { popup.close(); }
            }]
        });
        popup.show();
    },

    updateRenewButtonState: function () {
        var fn           = this,
            btnRenew     = fn.win.down('#btnRenew'),
            btnConfigure = fn.win.down('#btnConfigure'),
            domains      = fn.win.down('#settingsDomains'),
            provider     = fn.win.down('#settingsProvider'),
            creds        = fn._creds || {};

        if (btnConfigure) { btnConfigure.setDisabled(!provider || !provider.getValue()); }
        if (!btnRenew) { return; }

        if (!domains || !domains.getValue() || !provider || provider.getValue() !== 'ovh' ||
            !creds.application_key || !creds.secretSet) {
            btnRenew.disable();
        } else {
            btnRenew.enable();
        }
    },

    /* ── Layout ─────────────────────────────────────────────────────────── */
    getMainPanel: function () {
        return Ext.create('Ext.panel.Panel', {
            itemId: 'cardPanel',
            border: false,
            layout: 'fit'
        });
    }
});

Ext.define('AS.ARC.apps.certbot.main', {
    extend:     'AS.ARC._appBase',
    appTag:     'cappysan-certbot',
    title:      'Certbot',
    appMaxNum:  1,
    appOpenNum: 0,
    appIsReady: true,
    appWins:    [],

    createWindow: function () {
        var desktop = this.core.getDesktop(),
            app     = this;

        if ((this.appOpenNum === this.appMaxNum) || !this.appIsReady) {
            this.appWins[0].show();
            return;
        }

        this.appIsReady = false;

        var certbot = Ext.create('AS.ARC.apps.certbot.core', {
            app:     this,
            desktop: desktop,
            id:      this.id + '-' + Ext.id()
        });

        certbot.win.on('render', function () {
            app.appOpenNum++;
            app.appIsReady = true;
        });

        certbot.win.on('beforeclose', function () {
            app.appOpenNum--;
            app.appIsReady = true;
            app.appWins.pop();
        });

        certbot.win.show();
        this.appWins.push(certbot.win);
        return certbot.win;
    }
});
