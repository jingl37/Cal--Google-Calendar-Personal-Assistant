import * as DocumentPicker from 'expo-document-picker';
import { File as DeviceFile } from 'expo-file-system';
import * as ImagePicker from 'expo-image-picker';
import { Platform } from 'react-native';

export type Picked = { uri: string; name: string; mime: string; file?: File };
export type PickFrom = 'camera' | 'photos' | 'files';

/** The website has no camera screen of its own; the photo and file choices cover it. */
export const canTakePhotos = Platform.OS !== 'web';

/** Take or choose one photo or PDF. Null means the person changed their mind. */
export async function pickAttachment(from: PickFrom): Promise<Picked | null> {
  if (from === 'files') {
    const doc = await DocumentPicker.getDocumentAsync({ type: ['application/pdf', 'image/*'], copyToCacheDirectory: true });
    const asset = doc.canceled ? null : doc.assets[0];
    return asset ? { uri: asset.uri, name: asset.name, mime: asset.mimeType ?? 'application/pdf', file: asset.file } : null;
  }
  if (from === 'camera') {
    const permission = await ImagePicker.requestCameraPermissionsAsync();
    if (!permission.granted) throw new Error('Nico needs the camera for this. Allow it in Settings, or choose a photo instead.');
  }
  const options: ImagePicker.ImagePickerOptions = { mediaTypes: ['images'], quality: 0.85 };
  const shot = from === 'camera' ? await ImagePicker.launchCameraAsync(options) : await ImagePicker.launchImageLibraryAsync(options);
  const asset = shot.canceled ? null : shot.assets[0];
  return asset ? { uri: asset.uri, name: asset.fileName ?? 'photo.jpg', mime: asset.mimeType ?? 'image/jpeg', file: asset.file } : null;
}

/**
 * Put a file in a form. Expo's fetch can't send React Native's { uri } files
 * (it fails before anything leaves the phone), so the bytes are read here.
 */
export async function appendFile(form: FormData, field: string, picked: Picked) {
  if (Platform.OS === 'web') {
    form.append(field, picked.file ?? await (await fetch(picked.uri)).blob(), picked.name);
    return;
  }
  const bytes = await new DeviceFile(picked.uri).bytes();
  form.append(field, { bytes: async () => bytes, name: picked.name, type: picked.mime } as unknown as Blob);
}
