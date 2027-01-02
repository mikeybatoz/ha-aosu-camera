// AOSU app identity probe. Uses only synthetic request values; it never hooks
// credentials, account tokens, device traffic, or media.
Java.perform(function () {
  let stage = 'resolve';
  try {
    const Network = Java.use('com.thingclips.smart.android.network.ThingSmartNetWork');
    const Security = Java.use('com.thingclips.sdk.network.ThingNetworkSecurity');
    const Signer = Java.use('com.thingclips.sdk.network.ThingApiSignManager');
    const ActivityThread = Java.use('android.app.ActivityThread');
    const HashMap = Java.use('java.util.HashMap');
    const StringClass = Java.use('java.lang.String');
    const app = ActivityThread.currentApplication();
    if (app === null) throw new Error('application_unavailable');

    const packageName = String(app.getPackageName());
    const packageInfo = app.getPackageManager().getPackageInfo.overload(
      'java.lang.String', 'int'
    ).call(app.getPackageManager(), packageName, 0);
    const appVersion = String(packageInfo.versionName.value);
    if (packageName !== 'com.glazero.android' || appVersion !== '5.12.11') {
      send({
        event: 'aosu_profile_probe',
        status: 'error',
        stage: 'unsupported_app_build',
        package_name: packageName,
        app_version: appVersion
      });
      return;
    }
    if (Process.pointerSize !== 8) {
      send({event: 'aosu_profile_probe', status: 'error', stage: 'unsupported_process_architecture'});
      return;
    }

    const appId = String(Network.mAppId.value);
    const appIdBytes = StringClass.$new(appId).getBytes();
    const chKey = String(Security.getChKey.overload(
      'android.content.Context', '[B'
    ).call(Security, app, appIdBytes));

    stage = 'read_app_profile';
    const FileReader = Java.use('java.io.FileReader');
    const BufferedReader = Java.use('java.io.BufferedReader');
    const reader = BufferedReader.$new(FileReader.$new('/proc/self/maps'));
    let securityBase = null;
    let line;
    while ((line = reader.readLine()) !== null) {
      const text = String(line);
      if (/libthing_security\.so(?:\s|$)/i.test(text)) {
        const columns = text.trim().split(/\s+/);
        if (columns.length >= 6 && parseInt(columns[2], 16) === 0) {
          securityBase = columns[0].split('-')[0];
          break;
        }
      }
    }
    reader.close();
    if (!securityBase) throw new Error('security_library_unavailable');

    const object = ptr('0x' + securityBase).add(0x384f0);
    const first = object.readU8();
    let dataPointer;
    let length;
    if (first & 1) {
      length = Number(object.add(8).readU64().toString());
      dataPointer = object.add(16).readPointer();
    } else {
      length = first >> 1;
      dataPointer = object.add(1);
    }
    if (length < 16 || length > 512 || dataPointer.isNull()) {
      throw new Error('profile_not_initialized');
    }
    const signingKey = dataPointer.readUtf8String(length);
    if (!signingKey) throw new Error('profile_not_initialized');

    stage = 'verify_synthetic_signatures';
    const requestId = 'synthetic-request-id';
    const ecode = 'synthetic-ecode';
    const params = HashMap.$new();
    const synthetic = {
      a: 'thing.m.user.username.token.get',
      v: '2.0',
      clientId: appId,
      time: '1700000000',
      requestId: requestId,
      lang: 'en_US',
      deviceId: 'synthetic-device-id',
      appVersion: appVersion,
      ttid: 'android',
      os: 'Android',
      sdkVersion: '6.7.0',
      et: '3',
      chKey: chKey,
      postData: 'synthetic-ciphertext'
    };
    Object.keys(synthetic).forEach(function (key) {
      params.put(key, synthetic[key]);
    });
    const signature = String(Signer.generateSignatureSdk.overload(
      'java.util.Map'
    ).call(Signer, params));
    const names = Signer.bdpdqbp.value.toArray();
    const fields = [];
    for (let index = 0; index < names.length; index++) {
      const key = String(names[index]);
      const value = params.get(key);
      if (value !== null && value !== undefined && String(value).length) {
        fields.push(key + '=' + String(value));
      }
    }
    fields.sort(function (left, right) {
      return left.slice(0, left.indexOf('=')).localeCompare(
        right.slice(0, right.indexOf('='))
      );
    });

    const preBody = Security.getEncryptoKey.overload(
      'java.lang.String', 'java.lang.String'
    ).call(Security, requestId, null);
    const sessionBody = Security.getEncryptoKey.overload(
      'java.lang.String', 'java.lang.String'
    ).call(Security, requestId, ecode);
    function bytesHex(bytes) {
      let output = '';
      for (let index = 0; index < bytes.length; index++) {
        output += ('0' + (bytes[index] & 255).toString(16)).slice(-2);
      }
      return output;
    }

    send({
      event: 'aosu_profile_probe',
      status: 'ok',
      package_name: packageName,
      app_version: appVersion,
      client_id: appId,
      ch_key: chKey,
      signing_key: signingKey,
      signature: signature,
      canonical_message: fields.join('||'),
      request_id: requestId,
      ecode: ecode,
      pre_body_hex: bytesHex(preBody),
      session_body_hex: bytesHex(sessionBody)
    });
  } catch (_error) {
    send({event: 'aosu_profile_probe', status: 'error', stage: stage});
  }
});
